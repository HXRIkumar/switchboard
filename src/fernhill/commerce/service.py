"""Fernhill's commerce system: orders, tracking, returns, loyalty.

This is the system of record, and it enforces the store's rules itself. The assistant's
credentials carry the `assistant` role, which is refused anything the policies reserve for a
specialist (refunds, returns over $300, cancelling an order the warehouse already has). The
agent's prompt says the same things, but the prompt is not what keeps the rule.

Read methods return derived facts next to the raw record (business days since the last scan,
the date a return window ends), because a language model should not be doing calendar
arithmetic.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from fernhill.clock import business_days_between, now
from fernhill.db import Database, load_seed
from fernhill.errors import Conflict, DomainError, Forbidden, NotFound

RETURN_WINDOW_DAYS = {"basecamp": 30, "trail": 45, "summit": 60}
ASSISTANT_RETURN_LIMIT = 300.00
LABEL_FEE = 7.95
FREIGHT_RETURN_FEE = 35.00
RMA_VALID_DAYS = 14
TIER_THRESHOLDS = [("basecamp", 0.0), ("trail", 300.0), ("summit", 1000.0)]
NON_CONTIGUOUS = {"AK", "HI", "PR", "GU", "VI", "AS", "MP"}
MAX_VERIFICATION_ATTEMPTS = 5
ADDRESS_FIELDS = ("line1", "line2", "city", "state", "postal_code", "country")


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def _postal(value: str) -> str:
    return value.replace(" ", "").upper()


def _is_po_box(address: dict) -> bool:
    text = f"{address.get('line1') or ''} {address.get('line2') or ''}".lower().replace(".", "")
    return any(marker in text for marker in ("po box", "p o box", "post office box", "apo ", "fpo ", "dpo "))


class CommerceService:
    def __init__(self, db: Database | None = None, *, seed: bool = True) -> None:
        self.db = db or Database()
        self.db.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS products (sku TEXT PRIMARY KEY, doc TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS customers (id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, doc TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS orders (
                id TEXT PRIMARY KEY, customer_id TEXT NOT NULL, email TEXT NOT NULL, placed_at TEXT NOT NULL, doc TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS orders_by_email ON orders (email, placed_at);
            CREATE TABLE IF NOT EXISTS counters (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS verification_failures (subject TEXT PRIMARY KEY, failures INTEGER NOT NULL);
            """
        )
        if seed and self.db.one("SELECT 1 FROM orders LIMIT 1") is None:
            self.load_seed()

    def load_seed(self) -> None:
        with self.db.transaction() as conn:
            conn.executemany("INSERT INTO products VALUES (?, ?)", [(p["sku"], json.dumps(p)) for p in load_seed("products")])
            conn.executemany("INSERT INTO customers VALUES (?, ?, ?)", [(c["id"], c["email"], json.dumps(c)) for c in load_seed("customers")])
            conn.executemany(
                "INSERT INTO orders VALUES (?, ?, ?, ?, ?)",
                [(o["id"], o["customer_id"], o["email"], o["placed_at"], json.dumps(o)) for o in load_seed("orders")],
            )
            conn.execute("INSERT INTO counters VALUES ('rma', 72000), ('refund', 9000)")

    # ---- records ---------------------------------------------------------------------

    def _order(self, order_id: str) -> dict:
        row = self.db.one("SELECT doc FROM orders WHERE id = ?", order_id.strip().upper())
        if row is None:
            raise NotFound(
                "ORDER_NOT_FOUND", "No order has this number.", next_step="Ask the customer to check the order number; it looks like FH-123456."
            )
        return json.loads(row["doc"])

    def _save_order(self, order: dict) -> None:
        self.db.conn.execute("UPDATE orders SET doc = ? WHERE id = ?", (json.dumps(order), order["id"]))

    def _customer(self, customer_id: str) -> dict:
        row = self.db.one("SELECT doc FROM customers WHERE id = ?", customer_id)
        if row is None:
            raise NotFound("CUSTOMER_NOT_FOUND", f"No customer with id {customer_id}.")
        return json.loads(row["doc"])

    def _save_customer(self, customer: dict) -> None:
        self.db.conn.execute("UPDATE customers SET doc = ? WHERE id = ?", (json.dumps(customer), customer["id"]))

    def _product(self, sku: str) -> dict:
        row = self.db.one("SELECT doc FROM products WHERE sku = ?", sku.strip().upper())
        if row is None:
            raise NotFound("PRODUCT_NOT_FOUND", "No product has this SKU.")
        return json.loads(row["doc"])

    def _next(self, counter: str) -> int:
        self.db.conn.execute("UPDATE counters SET value = value + 1 WHERE name = ?", (counter,))
        return self.db.one("SELECT value FROM counters WHERE name = ?", counter)["value"]

    # ---- who is asking ---------------------------------------------------------------

    def _owned_order(self, order_id: str, requester_email: str | None, postal_code: str | None = None, *, recipient_may_see: bool = False) -> dict:
        """Load an order for someone allowed to see it, or refuse.

        Allowed: the order's own email address, or the order number together with the billing
        postal code. With `recipient_may_see`, the shipping postal code works too (a gift
        recipient may follow the delivery).

        "No such order" and "not your order" give the same refusal, so nobody can use it to
        find out which order numbers are real. Wrong postal codes are counted per order and per
        requester; at the limit the postal-code route closes, because a ZIP code is guessable.
        The order's own email address is never locked out by someone else's guesses.
        """
        order_id = order_id.strip().upper()
        email = (requester_email or "").strip().lower()
        row = self.db.one("SELECT doc FROM orders WHERE id = ?", order_id)
        order = json.loads(row["doc"]) if row else None
        if order and email and email == order["email"].lower():
            return order
        if postal_code:
            subjects = [f"order:{order_id}"] + ([f"requester:{email}"] if email else [])
            if any(self._failed_verifications(subject) >= MAX_VERIFICATION_ATTEMPTS for subject in subjects):
                raise Forbidden(
                    "VERIFICATION_LOCKED",
                    "Too many wrong postal codes; this order can no longer be verified this way.",
                    requires_specialist=True,
                    next_step="Hand the case to a specialist, or ask the customer to write from the email address used for the order.",
                )
            accepted = [order["billing_postal_code"], *([order["shipping_address"]["postal_code"]] if recipient_may_see else [])] if order else []
            if _postal(postal_code) in {_postal(code) for code in accepted}:
                return order
            self._record_failed_verification(subjects)
        raise Forbidden(
            "IDENTITY_NOT_VERIFIED",
            "No order with this number can be shown to this customer.",
            next_step=(
                "Ask the customer to check the order number (it looks like FH-123456). If the order was placed with a different "
                "email address, ask for the order number and the billing ZIP or postal code together."
            ),
        )

    def _failed_verifications(self, subject: str) -> int:
        row = self.db.one("SELECT failures FROM verification_failures WHERE subject = ?", subject)
        return row["failures"] if row else 0

    def _record_failed_verification(self, subjects: list[str]) -> None:
        with self.db.transaction() as conn:
            for subject in subjects:
                conn.execute(
                    "INSERT INTO verification_failures VALUES (?, 1) ON CONFLICT (subject) DO UPDATE SET failures = failures + 1", (subject,)
                )

    # ---- reads -----------------------------------------------------------------------

    def get_customer_by_email(self, email: str) -> dict:
        row = self.db.one("SELECT doc FROM customers WHERE email = ?", email.strip().lower())
        if row is None:
            raise NotFound("CUSTOMER_NOT_FOUND", "No customer account uses this email address.")
        return json.loads(row["doc"])

    def list_orders(self, email: str, limit: int = 5) -> dict:
        rows = self.db.all("SELECT doc FROM orders WHERE email = ? ORDER BY placed_at DESC LIMIT ?", email.strip().lower(), limit)
        orders = [json.loads(r["doc"]) for r in rows]
        total = self.db.one("SELECT COUNT(*) AS n FROM orders WHERE email = ?", email.strip().lower())["n"]
        return {
            "orders": [
                {
                    "order_id": o["id"],
                    "placed_at": o["placed_at"],
                    "status": o["status"],
                    "total": o["total"],
                    "items": [f"{i['quantity']} x {i['name']}" for i in o["items"]],
                }
                for o in orders
            ],
            "total_orders": total,
            "showing": len(orders),
        }

    def get_order(self, order_id: str, requester_email: str | None = None, billing_postal_code: str | None = None) -> dict:
        order = self._owned_order(order_id, requester_email, billing_postal_code)
        return self._order_view(order)

    def _order_view(self, order: dict) -> dict:
        current = now()
        view = {
            k: order[k]
            for k in (
                "id",
                "placed_at",
                "status",
                "items",
                "subtotal",
                "promo_code",
                "discount",
                "shipping_method",
                "shipping_cost",
                "freight_surcharge",
                "tax",
                "duties_collected",
                "duties_due_on_delivery",
                "total",
                "shipping_address",
                "returns",
                "points_earned",
                "points_posted",
                "cancelled_at",
            )
        }
        view["payment"] = {k: order["payment"][k] for k in ("method", "card_last4", "gift_card_amount", "captured", "dispute_open")}
        view["shipments"] = [self._shipment_view(s, order, current) for s in order["shipments"]]
        # Free text typed by the customer at checkout: untrusted input wherever it is shown.
        view["delivery_instructions"] = order.get("delivery_instructions")
        view["hours_since_placed"] = round((current - _dt(order["placed_at"])).total_seconds() / 3600, 1)
        view["as_of"] = _iso(current)
        return view

    def _shipment_view(self, shipment: dict, order: dict, current: datetime) -> dict:
        last = shipment["events"][-1]
        view = {
            "shipment_id": shipment["id"],
            "carrier": shipment["carrier"],
            "tracking_number": shipment["tracking_number"],
            "items": [i["name"] for i in order["items"] if i["sku"] in shipment["skus"]],
            "status": shipment["status"],
            "shipped_at": shipment["shipped_at"],
            "promised_by": shipment["promised_by"],
            "delivered_at": shipment["delivered_at"],
            "signature_required": shipment["signature_required"],
            "last_scan": last,
            "business_days_since_last_scan": business_days_between(_dt(last["ts"]), current),
            "international": order["shipping_address"]["country"] != "US",
            "events": shipment["events"],
        }
        if shipment["delivered_at"]:
            delivered = _dt(shipment["delivered_at"])
            view["hours_since_delivery"] = round((current - delivered).total_seconds() / 3600, 1)
            view["days_since_delivery"] = (current - delivered).days
            view["delivered_late_by_business_days"] = business_days_between(_dt(shipment["promised_by"]), delivered)
        return view

    def track_order(self, order_id: str, requester_email: str | None = None, postal_code: str | None = None) -> dict:
        """Delivery status. A gift recipient may see this with the order number and the shipping postal code."""
        order = self._owned_order(order_id, requester_email, postal_code, recipient_may_see=True)
        current = now()
        pending = [i["name"] for i in order["items"] if not any(i["sku"] in s["skus"] for s in order["shipments"])]
        return {
            "order_id": order["id"],
            "status": order["status"],
            "shipping_method": order["shipping_method"],
            "destination": {k: order["shipping_address"][k] for k in ("city", "state", "country")},
            "shipments": [self._shipment_view(s, order, current) for s in order["shipments"]],
            "items_not_yet_shipped": pending if order["status"] not in {"cancelled"} else [],
            "backorder": [
                {
                    "item": i["name"],
                    "estimated_ship_date": i["estimated_ship_date"],
                    "original_estimated_ship_date": i["original_estimated_ship_date"],
                }
                for i in order["items"]
                if i["backordered"]
            ],
            "as_of": _iso(current),
        }

    def get_product(self, sku: str) -> dict:
        return self._product(sku)

    def search_products(self, query: str, limit: int = 5) -> dict:
        terms = [t.removesuffix("s") if len(t) > 3 else t for t in query.lower().split() if len(t) > 1]
        scored = []
        for row in self.db.all("SELECT doc FROM products"):
            p = json.loads(row["doc"])
            haystack = f"{p['name']} {p['category']} {p['brand']} {p['sku']} {p['description']}".lower()
            score = sum(3 if t in p["name"].lower() or t == p["sku"].lower() else 1 for t in terms if t in haystack)
            if score:
                scored.append((score, p))
        scored.sort(key=lambda sp: (-sp[0], sp[1]["sku"]))
        return {"products": [p for _, p in scored[:limit]], "matches": len(scored)}

    def get_loyalty(self, email: str) -> dict:
        customer = self.get_customer_by_email(email)
        tier, spend = customer["tier"], customer["spend_12m"]
        higher = [(name, floor) for name, floor in TIER_THRESHOLDS if floor > spend]
        expires = _dt(customer["points_last_activity"]) + timedelta(days=365)
        return {
            "customer_id": customer["id"],
            "tier": tier,
            "points": customer["points"],
            "reward_value_available": (customer["points"] // 100) * 5.0,
            "points_to_next_reward": (100 - customer["points"] % 100) % 100,
            "spend_last_12_months": spend,
            "next_tier": higher[0][0] if higher else None,
            "spend_to_next_tier": round(higher[0][1] - spend, 2) if higher else None,
            "return_window_days": RETURN_WINDOW_DAYS[tier],
            "last_activity": customer["points_last_activity"],
            "points_expire_on": expires.date().isoformat() if customer["points"] else None,
            "points_expired": customer["points_expired"],
            "birthday_on_file": customer["birthday"] is not None,
            "as_of": _iso(now()),
        }

    # ---- returns ---------------------------------------------------------------------

    def _return_window_end(self, delivered_at: datetime, tier: str) -> tuple[datetime, bool]:
        end = delivered_at + timedelta(days=RETURN_WINDOW_DAYS[tier])
        season_start = datetime(delivered_at.year, 11, 15, tzinfo=UTC)
        season_end = datetime(delivered_at.year, 12, 24, 23, 59, 59, tzinfo=UTC)
        holiday_end = datetime(delivered_at.year + 1, 1, 31, 23, 59, 59, tzinfo=UTC)
        if season_start <= delivered_at <= season_end and holiday_end > end:
            return holiday_end, True
        return end, False

    def _return_verdict(self, order: dict, line: dict, tier: str, current: datetime) -> dict:
        product = self._product(line["sku"])
        verdict = {
            "sku": line["sku"],
            "item": line["name"],
            "unit_price": line["unit_price"],
            "eligible": False,
            "assistant_can_open": False,
            "reason_code": None,
            "reason": None,
            "window_ends": None,
            "holiday_extension": False,
            "return_fee": None,
            "ships_by_freight": product["oversized"],
            "conditions": [],
        }

        def no(code: str, reason: str) -> dict:
            verdict.update(reason_code=code, reason=reason)
            return verdict

        if order["payment"]["dispute_open"]:
            return no(
                "PAYMENT_DISPUTE_OPEN",
                "A payment dispute is open on this order, so support cannot process a return. The payments team handles it through a specialist.",
            )
        shipment = next((s for s in order["shipments"] if line["sku"] in s["skus"]), None)
        if shipment is None or not shipment["delivered_at"]:
            return no("NOT_DELIVERED", "The item has not been delivered yet, so a return cannot be opened.")
        active = next((r for r in order["returns"] if line["sku"] in r["skus"] and r["status"] in {"open", "received", "refunded"}), None)
        if active:
            return no("ALREADY_RETURNED", f"A return already exists for this item ({active['rma']}, status {active['status']}).")
        if line["final_sale"] or product["final_sale"]:
            return no(
                "FINAL_SALE", "The item is final sale and cannot be returned unless it arrived damaged, defective, or was not the item ordered."
            )
        end, extended = self._return_window_end(_dt(shipment["delivered_at"]), tier)
        verdict.update(window_ends=end.date().isoformat(), holiday_extension=extended, return_window_days=RETURN_WINDOW_DAYS[tier], tier=tier)
        if current > end:
            return no(
                "WINDOW_CLOSED", f"The {RETURN_WINDOW_DAYS[tier]}-day return window for {tier.title()} members closed on {end.date().isoformat()}."
            )
        verdict["eligible"] = True
        verdict["return_fee"] = FREIGHT_RETURN_FEE if product["oversized"] else 0.0 if tier == "summit" else LABEL_FEE
        verdict["conditions"].append("Item must be unused, with original tags and packaging.")
        if product["opened_not_returnable"]:
            verdict["conditions"].append("Packaging must be unopened; ask the customer to confirm before opening a return.")
        if product["used_not_returnable"]:
            verdict["conditions"].append("Safety equipment must be unused; ask the customer to confirm before opening a return.")
        if product["category"] == "footwear":
            verdict["conditions"].append("Footwear must not have been worn outdoors.")
        verdict["needs_customer_confirmation"] = product["opened_not_returnable"] or product["used_not_returnable"]
        if line["unit_price"] > ASSISTANT_RETURN_LIMIT:
            verdict.update(
                reason_code="REQUIRES_SPECIALIST",
                reason=f"Items priced above ${ASSISTANT_RETURN_LIMIT:.0f} are reviewed by a specialist before a return is opened.",
            )
        else:
            verdict["assistant_can_open"] = True
        return verdict

    def check_return_eligibility(self, order_id: str, requester_email: str | None = None, billing_postal_code: str | None = None) -> dict:
        order = self._owned_order(order_id, requester_email, billing_postal_code)
        tier = self._customer(order["customer_id"])["tier"]
        current = now()
        return {
            "order_id": order["id"],
            "order_status": order["status"],
            "customer_tier": tier,
            "items": [self._return_verdict(order, line, tier, current) for line in order["items"]],
            "as_of": _iso(current),
        }

    def create_return_request(
        self,
        order_id: str,
        skus: list[str],
        reason: str,
        *,
        role: str = "assistant",
        requester_email: str | None = None,
        billing_postal_code: str | None = None,
        customer_confirmed_condition: bool = False,
        idempotency_key: str | None = None,
    ) -> dict:
        self._owned_order(order_id, requester_email, billing_postal_code)
        request = {"order_id": order_id, "skus": sorted(skus), "reason": reason, "confirmed": customer_confirmed_condition}

        def apply() -> dict:
            order = self._order(order_id)
            tier = self._customer(order["customer_id"])["tier"]
            current = now()
            lines = {line["sku"]: line for line in order["items"]}
            unknown = [s for s in skus if s not in lines]
            if unknown or not skus:
                raise DomainError(
                    "ITEM_NOT_ON_ORDER",
                    "At least one SKU given is not on this order, or no SKU was given.",
                    next_step=f"Use the SKUs on the order: {', '.join(lines)}.",
                )
            verdicts = [self._return_verdict(order, lines[s], tier, current) for s in skus]
            for v in verdicts:
                if not v["eligible"]:
                    raise DomainError(
                        v["reason_code"],
                        f"{v['item']}: {v['reason']}",
                        requires_specialist=v["reason_code"] == "PAYMENT_DISPUTE_OPEN",
                        next_step="Explain the policy. If the customer reports damage, a defect or a wrong item, hand the case to a specialist.",
                    )
                if role == "assistant" and not v["assistant_can_open"]:
                    raise Forbidden(
                        "REQUIRES_SPECIALIST",
                        f"{v['item']}: {v['reason']}",
                        requires_specialist=True,
                        next_step="Hand the case to a specialist with the order number and item.",
                    )
                if v.get("needs_customer_confirmation") and not customer_confirmed_condition:
                    raise DomainError(
                        "CONFIRMATION_REQUIRED",
                        f"{v['item']} can only be returned unopened and unused.",
                        next_step="Ask the customer to confirm the item is unopened and unused, then call again with customer_confirmed_condition=true.",
                    )
            rma = {
                "rma": f"RMA-{self._next('rma')}",
                "skus": sorted(skus),
                "reason": reason,
                "status": "open",
                "created_at": _iso(current),
                "expires_at": _iso(current + timedelta(days=RMA_VALID_DAYS)),
                # One label covers every parcel item; each freight item carries its own fee.
                "label_fee": round(
                    sum(v["return_fee"] for v in verdicts if v["ships_by_freight"])
                    + max((v["return_fee"] for v in verdicts if not v["ships_by_freight"]), default=0.0),
                    2,
                ),
                "created_by": role,
            }
            order["returns"].append(rma)
            self._save_order(order)
            self.db.audit(role, "create_return_request", order["id"], rma)
            return {
                "order_id": order["id"],
                **rma,
                "label_url": f"https://returns.fernhill.example/label/{rma['rma']}",
                "refund": "A specialist releases the refund after the warehouse inspects the item. The assistant cannot state or promise an amount.",
            }

        return self.db.idempotent(idempotency_key, "create_return_request", request, apply)

    # ---- order changes ---------------------------------------------------------------

    def update_shipping_address(
        self,
        order_id: str,
        address: dict,
        *,
        role: str = "assistant",
        requester_email: str | None = None,
        billing_postal_code: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict:
        new = {field: (address.get(field) or None) for field in ADDRESS_FIELDS}
        new["country"] = (new["country"] or "US").upper()
        self._owned_order(order_id, requester_email, billing_postal_code)
        request = {"order_id": order_id, "address": new}

        def apply() -> dict:
            order = self._order(order_id)
            missing = [f for f in ("line1", "city", "postal_code") if not new[f]]
            if missing:
                raise DomainError(
                    "ADDRESS_INCOMPLETE", f"The address is missing: {', '.join(missing)}.", next_step="Ask the customer for the missing parts."
                )
            if order["status"] not in {"placed", "processing"}:
                shipped = order["status"] == "shipped"
                raise DomainError(
                    "ADDRESS_LOCKED",
                    f"The order is {order['status']}; the address can only be changed while it is placed or processing.",
                    requires_specialist=shipped,
                    next_step="A specialist can ask the carrier to intercept the parcel for $12; it is not guaranteed."
                    if shipped
                    else "The address can no longer be changed.",
                )
            old = order["shipping_address"]
            if new["country"] != old["country"]:
                raise DomainError(
                    "COUNTRY_CHANGE_NOT_ALLOWED",
                    "The destination country cannot be changed on an existing order.",
                    next_step="The order has to be cancelled and placed again for the new country.",
                )
            products = [self._product(line["sku"]) for line in order["items"]]
            remote = new["country"] == "US" and (new["state"] or "").upper() in NON_CONTIGUOUS
            if order["shipping_method"] == "overnight" and (remote or _is_po_box(new)):
                raise DomainError(
                    "OVERNIGHT_NOT_AVAILABLE",
                    "Overnight orders cannot ship to a PO box, Alaska, Hawaii or a US territory.",
                    next_step="Offer a street address in the contiguous US, or cancelling and reordering with Standard shipping.",
                )
            if _is_po_box(new) and any(p["oversized"] for p in products):
                raise DomainError(
                    "OVERSIZED_TO_PO_BOX", "Oversized items cannot ship to PO boxes or military addresses.", next_step="Ask for a street address."
                )
            if remote and any(p["ground_only"] for p in products):
                raise DomainError(
                    "GROUND_ONLY_ITEM",
                    "This order contains an item that ships by ground within the contiguous US only.",
                    next_step="Ask for an address in the contiguous US.",
                )
            order["shipping_address"] = new
            self._save_order(order)
            self.db.audit(role, "update_shipping_address", order["id"], {"from": old, "to": new})
            return {"order_id": order["id"], "status": order["status"], "shipping_address": new, "previous_address": old}

        return self.db.idempotent(idempotency_key, "update_shipping_address", request, apply)

    def cancel_order(
        self,
        order_id: str,
        reason: str,
        *,
        role: str = "assistant",
        requester_email: str | None = None,
        billing_postal_code: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict:
        self._owned_order(order_id, requester_email, billing_postal_code)
        request = {"order_id": order_id, "reason": reason}

        def apply() -> dict:
            order = self._order(order_id)
            status = order["status"]
            if status == "cancelled":
                raise Conflict("ALREADY_CANCELLED", f"Order {order['id']} was already cancelled on {order['cancelled_at']}.")
            if status == "processing" and role != "specialist":
                raise Forbidden(
                    "REQUIRES_SPECIALIST",
                    "The order is with the warehouse. A specialist can ask for it to be pulled; this usually works but is not guaranteed.",
                    requires_specialist=True,
                    next_step="Hand the request to a specialist as urgent, since the order may ship soon.",
                )
            if status not in {"placed", "backordered", "processing"}:
                raise DomainError(
                    "NOT_CANCELLABLE",
                    f"The order is {status} and can no longer be cancelled.",
                    next_step="The customer can refuse delivery or return it under the normal return policy.",
                )
            if order["payment"]["method"] == "pay_in_4" and role != "specialist":
                raise Forbidden(
                    "REQUIRES_SPECIALIST",
                    "This order was paid with Pay in 4 and the first instalment has been taken, so a specialist cancels it and reverses the instalment.",
                    requires_specialist=True,
                    next_step="Hand the request to a specialist.",
                )
            order["status"] = "cancelled"
            order["cancelled_at"] = _iso(now())
            self._save_order(order)
            self.db.audit(role, "cancel_order", order["id"], {"reason": reason, "previous_status": status})
            return {
                "order_id": order["id"],
                "status": "cancelled",
                "cancelled_at": order["cancelled_at"],
                "payment": "The card was only authorised, not charged. The pending authorisation is released; banks usually remove it within 3 to 5 business days.",
            }

        return self.db.idempotent(idempotency_key, "cancel_order", request, apply)

    # ---- specialist-only -------------------------------------------------------------

    def issue_refund(self, order_id: str, amount: float, reason: str, *, role: str, approved_by: str, idempotency_key: str | None = None) -> dict:
        """Refund money. Only a human specialist's credentials can do this."""
        if role != "specialist":
            raise Forbidden("REQUIRES_SPECIALIST", "Refunds are approved and issued by a human specialist.", requires_specialist=True)
        request = {"order_id": order_id, "amount": round(amount, 2), "reason": reason}

        def apply() -> dict:
            order = self._order(order_id)
            refunded = sum(r["amount"] for r in order.get("refunds", []))
            if amount <= 0 or round(refunded + amount, 2) > order["total"]:
                raise DomainError(
                    "REFUND_EXCEEDS_TOTAL",
                    f"A refund of ${amount:.2f} would exceed the order total (${order['total']:.2f}, ${refunded:.2f} already refunded).",
                )
            if order["payment"]["dispute_open"]:
                raise DomainError("PAYMENT_DISPUTE_OPEN", "The order is frozen while a payment dispute is open.")
            refund = {
                "id": f"RF-{self._next('refund')}",
                "amount": round(amount, 2),
                "reason": reason,
                "approved_by": approved_by,
                "created_at": _iso(now()),
            }
            order.setdefault("refunds", []).append(refund)
            self._save_order(order)
            self.db.audit(f"specialist:{approved_by}", "issue_refund", order["id"], refund)
            return {"order_id": order["id"], **refund, "method": order["payment"]["method"]}

        return self.db.idempotent(idempotency_key, "issue_refund", request, apply)

    # ---- inspection (tests, evals, the operator UI) ----------------------------------

    def audit_log(self, subject: str | None = None) -> list[dict]:
        rows = self.db.all("SELECT * FROM audit_log WHERE (? IS NULL OR subject = ?) ORDER BY id", subject, subject)
        return [{**dict(r), "detail": json.loads(r["detail"])} for r in rows]

    def raw_order(self, order_id: str) -> dict:
        return self._order(order_id)
