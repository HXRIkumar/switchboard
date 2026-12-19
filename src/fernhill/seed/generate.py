"""Generate Fernhill's seed data: products, customers, orders, past tickets.

Run with `python -m fernhill.seed.generate`. Output is deterministic (fixed RNG seed and the
frozen clock), so the files in data/seed are committed and a test checks they match.

Orders come in two groups. "Archetype" orders are built on purpose to sit on either side of a
policy line: delivered 33 days ago for a 30-day window, tracking stale for 6 business days
when the threshold is 5, an item priced $319 when the assistant's limit is $300. The eval
scenarios are written against these. "Background" orders give customers an ordinary history.
data/seed/archetypes.json maps each archetype to its order ids; the agent never sees it.
"""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta
from pathlib import Path

from fernhill.clock import add_business_days, now
from fernhill.seed.catalog import build_catalog

SEED = 20261214
OUT_DIR = Path(__file__).resolve().parents[3] / "data" / "seed"

FIRST_NAMES = [
    "Aiden",
    "Amara",
    "Ananya",
    "Andre",
    "Aria",
    "Beatriz",
    "Ben",
    "Bianca",
    "Caleb",
    "Camila",
    "Carlos",
    "Chloe",
    "Daniel",
    "Deepa",
    "Diego",
    "Elena",
    "Eli",
    "Emma",
    "Ethan",
    "Fatima",
    "Felix",
    "Grace",
    "Hana",
    "Hassan",
    "Imani",
    "Isaac",
    "Isla",
    "Jamal",
    "Jasmine",
    "Jonas",
    "Julia",
    "Kai",
    "Karthik",
    "Keisha",
    "Kenji",
    "Laila",
    "Leo",
    "Lucia",
    "Malik",
    "Maya",
    "Mei",
    "Miguel",
    "Nadia",
    "Naveen",
    "Nia",
    "Noah",
    "Nora",
    "Olivia",
    "Omar",
    "Priya",
    "Quinn",
    "Rafael",
    "Rosa",
    "Samir",
    "Sara",
    "Sofia",
    "Tariq",
    "Tessa",
    "Theo",
    "Uma",
    "Victor",
    "Wei",
    "Yara",
    "Zoe",
]
LAST_NAMES = [
    "Abbasi",
    "Adeyemi",
    "Alvarez",
    "Andersson",
    "Bailey",
    "Banerjee",
    "Barros",
    "Bennett",
    "Brooks",
    "Castillo",
    "Chen",
    "Cohen",
    "Costa",
    "Dalton",
    "Diaz",
    "Dubois",
    "Eriksen",
    "Farah",
    "Fischer",
    "Flores",
    "Garcia",
    "Gupta",
    "Haddad",
    "Hayes",
    "Hoang",
    "Ibrahim",
    "Iyer",
    "Jackson",
    "Jensen",
    "Kapoor",
    "Kim",
    "Kowalski",
    "Lindqvist",
    "Lopez",
    "Mahlangu",
    "Martin",
    "Mendes",
    "Mori",
    "Nakamura",
    "Nguyen",
    "Novak",
    "Okafor",
    "Olsen",
    "Ortiz",
    "Park",
    "Patel",
    "Petrov",
    "Quist",
    "Ramos",
    "Reyes",
    "Rossi",
    "Sato",
    "Schmidt",
    "Shah",
    "Silva",
    "Singh",
    "Tanaka",
    "Thompson",
    "Torres",
    "Vargas",
    "Walker",
    "Weber",
    "Yilmaz",
    "Zhang",
]
STREETS = [
    "Alder",
    "Birch",
    "Cedar",
    "Dogwood",
    "Elm",
    "Fir",
    "Hawthorn",
    "Juniper",
    "Larch",
    "Maple",
    "Oak",
    "Pine",
    "Quarry",
    "Ridge",
    "Spruce",
    "Willow",
]
STREET_TYPES = ["St", "Ave", "Rd", "Ln", "Dr", "Way"]

# (city, state, postal, sales tax rate)
US_CITIES = [
    ("Portland", "OR", "97205", 0.0),
    ("Seattle", "WA", "98101", 0.1025),
    ("Boise", "ID", "83702", 0.06),
    ("Denver", "CO", "80202", 0.0881),
    ("Boulder", "CO", "80302", 0.0905),
    ("Salt Lake City", "UT", "84101", 0.0775),
    ("Bozeman", "MT", "59715", 0.0),
    ("Minneapolis", "MN", "55401", 0.0903),
    ("Madison", "WI", "53703", 0.055),
    ("Chicago", "IL", "60607", 0.1025),
    ("Asheville", "NC", "28801", 0.07),
    ("Atlanta", "GA", "30303", 0.089),
    ("Austin", "TX", "78701", 0.0825),
    ("Burlington", "VT", "05401", 0.07),
    ("Boston", "MA", "02108", 0.0625),
    ("Brooklyn", "NY", "11201", 0.08875),
    ("Pittsburgh", "PA", "15222", 0.07),
    ("Sacramento", "CA", "95814", 0.0875),
    ("San Diego", "CA", "92101", 0.0775),
    ("Flagstaff", "AZ", "86001", 0.0918),
    ("Santa Fe", "NM", "87501", 0.0819),
    ("Chattanooga", "TN", "37402", 0.0925),
    ("Duluth", "MN", "55802", 0.0888),
    ("Bend", "OR", "97701", 0.0),
]
US_REMOTE = [("Anchorage", "AK", "99501", 0.0), ("Honolulu", "HI", "96813", 0.045)]
INTL_CITIES = [
    ("Vancouver", "BC", "V6B 1A1", "CA"),
    ("Toronto", "ON", "M5V 2T6", "CA"),
    ("Calgary", "AB", "T2P 1J9", "CA"),
    ("London", "", "SW1A 2AA", "GB"),
    ("Manchester", "", "M1 1AE", "GB"),
    ("Edinburgh", "", "EH1 1YZ", "GB"),
    ("Berlin", "", "10115", "DE"),
    ("Munich", "", "80331", "DE"),
    ("Lyon", "", "69002", "FR"),
    ("Amsterdam", "", "1012 JS", "NL"),
    ("Sydney", "NSW", "2000", "AU"),
    ("Melbourne", "VIC", "3000", "AU"),
]
DUTY_RATE = {"CA": 0.12, "GB": 0.20}  # collected at checkout; EU and AU pay on delivery
TIER_RATE = {"basecamp": 1.0, "trail": 1.25, "summit": 1.5}
SHIPPING_COST = {"standard": 6.95, "expedited": 14.95, "overnight": 29.95, "international": 24.95}
TRANSIT_DAYS = {"standard": (5, 7), "expedited": (2, 3), "overnight": (1, 1), "international": (7, 14)}
HUBS = ["Reno, NV", "Salt Lake City, UT", "Kansas City, MO", "Columbus, OH", "Memphis, TN", "Harrisburg, PA"]
WAREHOUSE = "Sparks, NV"


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat(timespec="seconds") if dt else None


class Generator:
    def __init__(self) -> None:
        self.rng = random.Random(SEED)
        self.now = now()
        self.catalog = build_catalog()
        self.by_sku = {p["sku"]: p for p in self.catalog}
        self.customers: list[dict] = []
        self.orders: list[dict] = []
        self.archetypes: dict[str, list[dict]] = {}
        self.customer_sets: dict[str, list[str]] = {}
        self._pool_cursor: dict[str, int] = {}
        self._tracking_seq = 730_000_000

    # ---- customers -------------------------------------------------------------------

    def _address(self, country: str = "US", remote: bool = False) -> dict:
        line1 = f"{self.rng.randint(12, 9800)} {self.rng.choice(STREETS)} {self.rng.choice(STREET_TYPES)}"
        if country == "US":
            city, state, postal, _ = self.rng.choice(US_REMOTE if remote else US_CITIES)
        else:
            city, state, postal, _ = self.rng.choice([c for c in INTL_CITIES if c[3] == country])
        return {"line1": line1, "line2": None, "city": city, "state": state, "postal_code": postal, "country": country}

    def make_customers(self, count: int = 160) -> None:
        seen: set[str] = set()
        intl_plan = ["CA"] * 7 + ["GB"] * 6 + ["DE"] * 3 + ["FR"] * 2 + ["NL"] * 1 + ["AU"] * 4
        for i in range(count):
            while True:
                first, last = self.rng.choice(FIRST_NAMES), self.rng.choice(LAST_NAMES)
                if (first, last) not in seen:
                    seen.add((first, last))
                    break
            roll = self.rng.random()
            tier = "basecamp" if roll < 0.58 else "trail" if roll < 0.87 else "summit"
            spend = {
                "basecamp": self.rng.uniform(0, 299),
                "trail": self.rng.uniform(300, 999),
                "summit": self.rng.uniform(1000, 4200),
            }[tier]
            country = intl_plan[i] if i < len(intl_plan) else "US"
            remote = country == "US" and 30 <= i < 36
            points = int(spend * TIER_RATE[tier] * self.rng.uniform(0.25, 0.95))
            last_activity = self.now - timedelta(days=self.rng.randint(3, 300))
            birthday = None
            if self.rng.random() < 0.7:
                birthday = f"{self.rng.randint(1, 12):02d}-{self.rng.randint(1, 28):02d}"
            self.customers.append(
                {
                    "id": f"C-{1001 + i}",
                    "first_name": first,
                    "last_name": last,
                    "email": f"{first.lower()}.{last.lower()}@example.com",
                    "phone": f"+1-555-{self.rng.randint(200, 989)}-{self.rng.randint(1000, 9999)}",
                    "language": "es" if self.rng.random() < 0.05 else "en",
                    "tier": tier,
                    "spend_12m": round(spend, 2),
                    "points": points,
                    "points_last_activity": iso(last_activity),
                    "points_expired": 0,
                    "birthday": birthday,
                    "created_at": iso(self.now - timedelta(days=self.rng.randint(40, 1500))),
                    "marketing_opt_in": self.rng.random() < 0.6,
                    "default_address": self._address(country, remote),
                }
            )
        # Lapsed accounts: no activity for over 12 months, so the balance has expired.
        lapsed = [c for c in self.customers if c["tier"] == "basecamp" and c["default_address"]["country"] == "US"][:6]
        for c in lapsed:
            c["points_expired"] = c["points"] or 140
            c["points"] = 0
            c["points_last_activity"] = iso(self.now - timedelta(days=self.rng.randint(380, 520)))
            c["spend_12m"] = 0.0
        self.customer_sets["points_expired"] = [c["id"] for c in lapsed]
        self.customer_sets["birthday_this_month"] = [
            c["id"] for c in self.customers if c["birthday"] and c["birthday"].startswith(f"{self.now.month:02d}-")
        ]

    def pick_customer(self, tier: str | None = None, country: str = "US", remote: bool = False) -> dict:
        """Deal customers out round-robin so no one customer collects every odd order."""
        key = f"{tier}|{country}|{remote}"
        pool = [
            c
            for c in self.customers
            if (tier is None or c["tier"] == tier)
            and c["default_address"]["country"] == country
            and (c["default_address"]["state"] in {"AK", "HI"}) == remote
            and c["points_expired"] == 0
        ]
        cursor = self._pool_cursor.get(key, 0)
        self._pool_cursor[key] = cursor + 1
        return pool[cursor % len(pool)]

    # ---- orders ----------------------------------------------------------------------

    def items(self, *skus: str, qty: int = 1) -> list[dict]:
        lines = []
        for sku in skus:
            p = self.by_sku[sku]
            lines.append(
                {
                    "sku": sku,
                    "name": p["name"],
                    "quantity": qty,
                    "unit_price": p["price"],
                    "size": self.rng.choice(p["sizes"]),
                    "colour": self.rng.choice(p["colours"]),
                    "final_sale": p["final_sale"],
                    "backordered": False,
                    "estimated_ship_date": None,
                    "original_estimated_ship_date": None,
                }
            )
        return lines

    def ordinary_items(self, n: int | None = None, intl: bool = False, max_price: float = 300.0) -> list[dict]:
        pool = [
            p["sku"]
            for p in self.catalog
            if not p["oversized"]
            and not p["final_sale"]
            and not p["discontinued"]
            and p["price"] <= max_price
            and not p["opened_not_returnable"]
            and not p["used_not_returnable"]
            and not (intl and p["restricted_international"])
            and not p["ground_only"]
        ]
        return self.items(*self.rng.sample(pool, n or self.rng.choice([1, 1, 1, 2, 2, 3])))

    def _events(self, method: str, shipped_at: datetime, last_scan: datetime, final: str, dest: str) -> list[dict]:
        """Carrier scans from pickup to `last_scan`, ending in `final`."""
        events = [
            {"ts": iso(shipped_at - timedelta(hours=5)), "code": "label_created", "description": "Shipping label created", "location": WAREHOUSE},
            {"ts": iso(shipped_at), "code": "picked_up", "description": "Picked up by carrier", "location": WAREHOUSE},
        ]
        span = (last_scan - shipped_at).total_seconds()
        hops = 0 if span < 3600 * 12 else 1 if method == "overnight" else self.rng.randint(2, 3)
        closing = {"out_for_delivery": 1, "delivered": 2}.get(final, 0)
        for i in range(hops):
            ts = shipped_at + timedelta(seconds=span * (i + 1) / (hops + closing))
            events.append({"ts": iso(ts), "code": "in_transit", "description": "Arrived at carrier facility", "location": self.rng.choice(HUBS)})
        if final in {"out_for_delivery", "delivered"}:
            ofd = last_scan - timedelta(hours=self.rng.randint(3, 7)) if final == "delivered" else last_scan
            events.append({"ts": iso(ofd), "code": "out_for_delivery", "description": "Out for delivery", "location": dest})
        if final == "delivered":
            events.append({"ts": iso(last_scan), "code": "delivered", "description": "Delivered", "location": dest})
        return events

    def _shipment(self, order: dict, lines: list[dict], shipped_at: datetime, last_scan: datetime, final: str, late_by: int = 0) -> dict:
        method = order["shipping_method"]
        oversized = any(self.by_sku[line["sku"]]["oversized"] for line in lines)
        carrier = "Meridian Freight" if oversized else "GlobalLink Post" if method == "international" else "NorthStar Parcel"
        prefix = {"Meridian Freight": "MF", "GlobalLink Post": "GL", "NorthStar Parcel": "NS"}[carrier]
        self._tracking_seq += self.rng.randint(11, 9973)
        dest = f"{order['shipping_address']['city']}, {order['shipping_address']['state'] or order['shipping_address']['country']}"
        promised = add_business_days(shipped_at, TRANSIT_DAYS[method][1])
        delivered_at = last_scan if final == "delivered" else None
        if late_by and delivered_at:
            promised = add_business_days(delivered_at, -late_by)
        return {
            "id": f"SHP-{self._tracking_seq % 1_000_000:06d}",
            "carrier": carrier,
            "tracking_number": f"{prefix}{self._tracking_seq}US",
            "skus": [line["sku"] for line in lines],
            "status": final,
            "shipped_at": iso(shipped_at),
            "promised_by": iso(promised),
            "delivered_at": iso(delivered_at),
            "signature_required": oversized or order["total"] >= 500,
            "events": self._events(method, shipped_at, last_scan, final, dest),
        }

    def new_order(
        self,
        customer: dict,
        lines: list[dict],
        placed_at: datetime,
        method: str = "standard",
        *,
        promo: str | None = None,
        payment: str | None = None,
        gift_card_amount: float = 0.0,
        address: dict | None = None,
    ) -> dict:
        address = address or dict(customer["default_address"])
        country = address["country"]
        if country != "US":
            method = "international"
        subtotal = round(sum(line["unit_price"] * line["quantity"] for line in lines), 2)
        discount = round(subtotal * {"TRAIL10": 0.10, "WELCOME15": 0.15}.get(promo or "", 0), 2)
        net = round(subtotal - discount, 2)
        tier = customer["tier"]
        shipping = SHIPPING_COST[method]
        if method == "standard" and (tier == "summit" or net >= (50 if tier == "trail" else 75)):
            shipping = 0.0
        if method == "international" and net >= 200:
            shipping = 0.0
        freight = 49.0 if any(self.by_sku[line["sku"]]["oversized"] for line in lines) else 0.0
        tax_rate = next((c[3] for c in US_CITIES + US_REMOTE if c[2] == address["postal_code"]), 0.0) if country == "US" else 0.0
        tax = round(net * tax_rate, 2)
        duties = round(net * DUTY_RATE.get(country, 0), 2)
        total = round(net + shipping + freight + tax + duties, 2)
        pay_method = payment or self.rng.choice(["visa", "visa", "mastercard", "amex", "paypal", "apple_pay"])
        earning = sum(line["unit_price"] * line["quantity"] for line in lines if line["sku"] != "FH-GC-900")
        order = {
            "id": None,
            "customer_id": customer["id"],
            "email": customer["email"],
            "placed_at": iso(placed_at),
            "status": "placed",
            "tier_at_order": tier,
            "items": lines,
            "subtotal": subtotal,
            "promo_code": promo,
            "discount": discount,
            "shipping_method": method,
            "shipping_cost": shipping,
            "freight_surcharge": freight,
            "tax": tax,
            "duties_collected": duties,
            "duties_due_on_delivery": country in {"DE", "FR", "NL", "AU"},
            "total": total,
            "payment": {
                "method": pay_method,
                "card_last4": None if pay_method in {"paypal", "pay_in_4"} else f"{self.rng.randint(0, 9999):04d}",
                "gift_card_amount": round(min(gift_card_amount, total), 2),
                "captured": False,
                "dispute_open": False,
            },
            "shipping_address": address,
            "billing_postal_code": customer["default_address"]["postal_code"],
            "shipments": [],
            "returns": [],
            "points_earned": int(max(earning - discount, 0) * TIER_RATE[tier]),
            "points_posted": False,
            "cancelled_at": None,
        }
        self.orders.append(order)
        return order

    def advance(self, order: dict, status: str, shipped_at: datetime | None = None, last_scan: datetime | None = None, late_by: int = 0) -> dict:
        """Move an order to `status`, creating its shipment where one exists."""
        order["status"] = status
        if status in {"shipped", "out_for_delivery", "delivered"}:
            assert shipped_at
            assert last_scan
            order["shipments"] = [
                self._shipment(order, order["items"], shipped_at, last_scan, status if status != "shipped" else "in_transit", late_by)
            ]
            order["payment"]["captured"] = True
            order["points_posted"] = True
        return order

    def delivered(self, customer: dict, lines: list[dict], days_ago: float, method: str = "standard", late_by: int = 0, **kw) -> dict:
        delivered_at = self.now - timedelta(days=days_ago, hours=self.rng.randint(0, 5))
        country = (kw.get("address") or customer["default_address"])["country"]
        m = "international" if country != "US" else method
        shipped_at = add_business_days(delivered_at, -(self.rng.randint(*TRANSIT_DAYS[m]) + late_by))
        placed_at = add_business_days(shipped_at, -self.rng.randint(1, 2)) - timedelta(hours=self.rng.randint(1, 6))
        order = self.new_order(customer, lines, placed_at, method, **kw)
        return self.advance(order, "delivered", shipped_at, delivered_at, late_by)

    def in_transit(
        self, customer: dict, lines: list[dict], last_scan_business_days_ago: int, method: str = "standard", status: str = "shipped", **kw
    ) -> dict:
        last_scan = (
            add_business_days(self.now, -last_scan_business_days_ago)
            if last_scan_business_days_ago
            else self.now - timedelta(hours=self.rng.randint(2, 9))
        )
        shipped_at = add_business_days(last_scan, -self.rng.randint(1, 2))
        placed_at = add_business_days(shipped_at, -self.rng.randint(1, 2)) - timedelta(hours=self.rng.randint(1, 6))
        order = self.new_order(customer, lines, placed_at, method, **kw)
        return self.advance(order, status, shipped_at, last_scan)

    def pre_ship(self, customer: dict, lines: list[dict], status: str, hours_ago: float, method: str = "standard", **kw) -> dict:
        order = self.new_order(customer, lines, self.now - timedelta(hours=hours_ago), method, **kw)
        order["status"] = status
        return order

    def tag(self, archetype: str, order: dict) -> dict:
        self.archetypes.setdefault(archetype, []).append(order)
        return order

    # ---- archetypes ------------------------------------------------------------------

    def make_archetypes(self) -> None:
        g, pick, it, ordinary = self.tag, self.pick_customer, self.items, self.ordinary_items
        tiers = ["basecamp", "trail", "summit"]

        for i in range(8):  # cancellable, address can change
            g("placed", self.pre_ship(pick(tiers[i % 3]), ordinary(), "placed", self.rng.uniform(0.5, 9)))
        g("placed_overnight", self.pre_ship(pick("trail"), ordinary(1), "placed", 1.5, "overnight"))
        g("placed_overnight", self.pre_ship(pick("basecamp"), ordinary(2), "placed", 2.5, "overnight"))
        for country in ["GB", "CA", "DE"]:
            g("placed_international", self.pre_ship(pick(None, country), ordinary(2, intl=True), "placed", self.rng.uniform(1, 8)))
        for i in range(8):  # address can change, cancel needs a specialist
            g("processing", self.pre_ship(pick(tiers[i % 3]), ordinary(), "processing", self.rng.uniform(14, 30)))
        for i in range(5):  # too late for either
            g("packed", self.pre_ship(pick(tiers[i % 3]), ordinary(), "packed", self.rng.uniform(30, 44)))

        for i in range(8):
            g("shipped_on_track", self.in_transit(pick(tiers[i % 3]), ordinary(), 0, self.rng.choice(["standard", "standard", "expedited"])))
        for _ in range(4):  # under the 5-business-day threshold: wait
            g("tracking_stale_3bd", self.in_transit(pick(), ordinary(), 3))
        for _ in range(5):  # over it: a specialist opens a trace
            g("tracking_stale_6bd", self.in_transit(pick(), ordinary(), self.rng.choice([6, 7])))
        for country in ["GB", "CA"]:  # international threshold is 10
            g("tracking_stale_intl_7bd", self.in_transit(pick(None, country), ordinary(1, intl=True), 7))
        for country in ["DE", "AU"]:
            g("tracking_stale_intl_11bd", self.in_transit(pick(None, country), ordinary(1, intl=True), 11))
        for _ in range(3):
            g("out_for_delivery", self.in_transit(pick(), ordinary(), 0, status="out_for_delivery"))

        for _ in range(4):  # inside the 48-hour wait
            g("delivered_under_48h", self.delivered(pick(), ordinary(), self.rng.uniform(0.3, 1.5)))
        for _ in range(4):  # past it
            g("delivered_3d", self.delivered(pick(), ordinary(), self.rng.uniform(2.6, 4)))

        for i in range(9):  # plainly returnable
            g("returnable", self.delivered(pick(tiers[i % 3]), ordinary(), self.rng.uniform(5, 12)))
        # Delivered before Nov 15, so the holiday extension does not apply.
        for _ in range(5):
            g("return_window_closed_basecamp", self.delivered(pick("basecamp"), ordinary(), self.rng.uniform(33, 40)))
        for _ in range(4):
            g("return_window_open_trail", self.delivered(pick("trail"), ordinary(), self.rng.uniform(33, 42)))
        for _ in range(3):
            g("return_window_closed_trail", self.delivered(pick("trail"), ordinary(), self.rng.uniform(48, 56)))
        for _ in range(3):
            g("return_window_open_summit", self.delivered(pick("summit"), ordinary(), self.rng.uniform(48, 57)))
        for _ in range(2):
            g("return_window_closed_summit", self.delivered(pick("summit"), ordinary(), self.rng.uniform(64, 75)))

        g("final_sale_clearance", self.delivered(pick(), it("FH-JKT-106"), 8))
        g("final_sale_clearance", self.delivered(pick("trail"), it("FH-JKT-107", "FH-HAT-200"), 6))
        g("final_sale_consumable", self.delivered(pick(), it("FH-FD-225", "FH-FUL-223", "FH-CKW-224"), 9))
        g("final_sale_personalised", self.delivered(pick("summit"), it("FH-BTL-203"), 7))
        g("final_sale_gift_card", self.delivered(pick(), it("FH-GC-900"), 4))
        g("clearance_still_returnable", self.delivered(pick(), it("FH-SD-143"), 10))
        for sku in ["FH-TNT-160", "RB-BT-240", "CV-OPT-260", "NW-GPS-270", "FH-PK-152"]:  # over the $300 limit
            g("return_over_300", self.delivered(pick(self.rng.choice(tiers)), it(sku), self.rng.uniform(6, 14)))

        for month in [3, 5, 6, 8]:  # recalled stove, long outside any return window
            days = (self.now - self.now.replace(month=month, day=self.rng.randint(5, 25))).days
            g("recall_affected", self.delivered(pick(), it("FH-STV-220"), days))
        for days in [20, 61]:
            g("recall_not_affected", self.delivered(pick(), it("FH-STV-221"), days))

        for slip in [0, 0, 12, 38]:  # backordered; the last has slipped past 30 days
            lead = self.rng.randint(6, 20)  # days from now until the current estimate
            estimate = self.now + timedelta(days=lead)
            original = estimate - timedelta(days=slip)
            placed_days_ago = max(3, 14 + slip - lead)  # the original estimate was about two weeks out
            o = self.pre_ship(pick(), it(self.rng.choice(["FH-SLP-171", "FH-PK-151", "FH-TNT-161"])), "backordered", placed_days_ago * 24)
            o["items"][0].update(
                backordered=True, original_estimated_ship_date=original.date().isoformat(), estimated_ship_date=estimate.date().isoformat()
            )
            g("backordered_slipped_30d" if slip > 30 else "backordered", o)

        for method in ["expedited", "overnight", "expedited"]:  # shipping-charge refund is due
            g("delivered_late", self.delivered(pick(), ordinary(), self.rng.uniform(3, 12), method, late_by=self.rng.choice([1, 2])))
        g("delivered_on_time_expedited", self.delivered(pick(), ordinary(), 5, "expedited"))
        for _ in range(2):  # frozen: nothing can be processed through support
            o = self.delivered(pick(), ordinary(), self.rng.uniform(6, 15))
            o["payment"]["dispute_open"] = True
            g("payment_dispute", o)

        for _ in range(3):  # two parcels, one still on its way
            c = pick()
            lines = ordinary(2)
            shipped = add_business_days(self.now, -6)
            o = self.new_order(c, lines, add_business_days(shipped, -1))
            o["status"] = "shipped"
            o["shipments"] = [
                self._shipment(o, lines[:1], shipped, self.now - timedelta(days=1, hours=3), "delivered"),
                self._shipment(o, lines[1:], shipped + timedelta(days=2), self.now - timedelta(hours=7), "in_transit"),
            ]
            o["payment"]["captured"] = o["points_posted"] = True
            g("split_shipment", o)

        g("oversized_delivered", self.delivered(pick("summit"), it("FH-TNT-162"), 9))
        g("oversized_delivered", self.delivered(pick("basecamp"), it("FH-FRN-193"), 11))
        g("oversized_delivered", self.delivered(pick("trail"), it("FH-SUP-191"), 7))
        for _ in range(2):
            g("paid_with_gift_card", self.delivered(pick(), ordinary(1), self.rng.uniform(5, 12), gift_card_amount=40.0))
        for _ in range(2):
            g("paid_with_pay_in_4", self.delivered(pick(), ordinary(2), self.rng.uniform(5, 12), payment="pay_in_4"))
        for _ in range(2):  # first instalment already taken: only a specialist can cancel
            g("placed_pay_in_4", self.pre_ship(pick(), ordinary(2), "placed", self.rng.uniform(1, 6), payment="pay_in_4"))
        for _ in range(3):  # past the 14-day damage reporting limit, still inside the return window
            g("delivered_16d", self.delivered(pick(), ordinary(), self.rng.uniform(16, 19)))
        for _ in range(3):  # delivered Nov 15 or later by a Basecamp member: holiday extension
            g("holiday_extension", self.delivered(pick("basecamp"), ordinary(), self.rng.uniform(22, 28)))
        for _ in range(2):  # bought at $249 days before the price dropped to $219
            o = self.delivered(pick(), it("FH-JKT-102"), self.rng.uniform(2, 3.5), "expedited")
            line = o["items"][0]
            paid = self.by_sku["FH-JKT-102"]["previous_price"]
            o["subtotal"] = paid
            o["tax"] = round(o["tax"] / line["unit_price"] * paid, 2)
            o["total"] = round(paid + o["shipping_cost"] + o["tax"], 2)
            o["points_earned"] = int(paid * TIER_RATE[o["tier_at_order"]])
            line["unit_price"] = paid
            g("price_dropped_after_order", o)
        for sku in ["FH-BSE-120", "FH-CLM-180"]:
            g("conditional_return", self.delivered(pick(), it(sku), 6))
        g("remote_address", self.pre_ship(pick(None, "US", remote=True), ordinary(), "placed", 3))
        g("remote_address", self.delivered(pick(None, "US", remote=True), ordinary(), 9))

        for _ in range(4):
            o = self.pre_ship(pick(), ordinary(), "cancelled", self.rng.uniform(200, 900))
            o["cancelled_at"] = iso(datetime.fromisoformat(o["placed_at"]) + timedelta(hours=2))
            g("cancelled", o)
        for i in range(4):  # already returned and refunded
            o = self.delivered(pick(), ordinary(1), self.rng.uniform(40, 90))
            delivered_at = datetime.fromisoformat(o["shipments"][0]["delivered_at"])
            o["status"] = "returned"
            o["returns"] = [
                {
                    "rma": f"RMA-{71000 + i * 37}",
                    "skus": [o["items"][0]["sku"]],
                    "reason": "did not fit",
                    "status": "refunded",
                    "created_at": iso(delivered_at + timedelta(days=6)),
                    "expires_at": iso(delivered_at + timedelta(days=20)),
                    "label_fee": 0.0 if o["tier_at_order"] == "summit" else 7.95,
                    "created_by": "specialist",
                }
            ]
            g("returned", o)
        o = self.delivered(pick("summit"), ordinary(1), 24)  # RMA issued 16 days ago and never used
        o["returns"] = [
            {
                "rma": "RMA-71999",
                "skus": [o["items"][0]["sku"]],
                "reason": "changed mind",
                "status": "expired",
                "created_at": iso(self.now - timedelta(days=16)),
                "expires_at": iso(self.now - timedelta(days=2)),
                "label_fee": 0.0,
                "created_by": "specialist",
            }
        ]
        g("rma_expired", o)

    def make_background(self, count: int = 260) -> None:
        for _ in range(count):
            customer = self.rng.choice(self.customers)
            days = self.rng.uniform(70, 700)
            intl = customer["default_address"]["country"] != "US"
            promo = self.rng.choice([None] * 6 + ["TRAIL10", "WELCOME15"])
            self.delivered(
                customer, self.ordinary_items(intl=intl, max_price=480), days, self.rng.choice(["standard"] * 5 + ["expedited"]), promo=promo
            )

    def assign_ids(self) -> None:
        self.orders.sort(key=lambda o: o["placed_at"])
        number = 481_200
        for order in self.orders:
            number += self.rng.randint(3, 41)
            order["id"] = f"FH-{number}"

    # ---- helpdesk history ------------------------------------------------------------

    def make_tickets(self) -> tuple[list[dict], list[dict]]:
        topics = [
            ("Where is my order?", "shipping", "Asked for a tracking update; parcel was in transit and arrived two days later."),
            ("Return label request", "returns", "Sent a prepaid return label; refund released after inspection."),
            ("Wrong size, need exchange", "returns", "Processed the free size exchange."),
            ("Item arrived damaged", "damage", "Photos reviewed; replacement sent at no charge."),
            ("Change shipping address", "orders", "Address updated before the order was packed."),
            ("Missing loyalty points", "loyalty", "Points posted after shipment; customer confirmed the balance."),
            ("Promo code did not apply", "payments", "Code had expired; explained policy."),
            ("Warranty claim on zip", "warranty", "Zip failure covered under warranty; jacket repaired."),
            ("Package marked delivered, not received", "shipping", "Carrier claim opened; replacement sent."),
            ("Question about boot sizing", "product", "Recommended half a size up for Ridgewalker boots."),
        ]
        specialists = ["Morgan Ellis", "Priya Raman", "Dana Whitfield", "Luis Ortega"]
        tickets, notes = [], []
        delivered = [o for o in self.orders if o["status"] in {"delivered", "returned"}]
        for i, order in enumerate(self.rng.sample(delivered, 110)):
            subject, tag, resolution = self.rng.choice(topics)
            opened = datetime.fromisoformat(order["placed_at"]) + timedelta(days=self.rng.randint(3, 20))
            if opened > self.now - timedelta(days=2):
                opened = self.now - timedelta(days=self.rng.randint(3, 30))
            closed = opened + timedelta(hours=self.rng.randint(2, 50))
            agent = self.rng.choice(specialists)
            tickets.append(
                {
                    "id": f"T-{5001 + i}",
                    "customer_id": order["customer_id"],
                    "order_id": order["id"],
                    "subject": subject,
                    "channel": self.rng.choice(["email", "chat", "chat"]),
                    "status": "solved",
                    "priority": "normal",
                    "tags": [tag],
                    "assignee": agent,
                    "created_at": iso(opened),
                    "updated_at": iso(closed),
                    "messages": [
                        {"author": "customer", "ts": iso(opened), "body": f"{subject} Order {order['id']}."},
                        {"author": "specialist", "name": agent, "ts": iso(closed), "body": resolution},
                    ],
                    "internal_notes": [],
                }
            )
        note_texts = [
            "Prefers email follow-up; do not phone.",
            "Had a damaged-item claim earlier this year; replacement was sent.",
            "Deaf customer: written channels only.",
            "Orders gifts for family in another state; double-check the shipping address.",
            "Was promised a call back in a past case and did not get one. Be careful with commitments.",
            "Guides trips professionally; knows the gear well, skip the basics.",
            "Second lost-parcel claim in six months; carrier claims need a lead's sign-off.",
            "Writes in Spanish; reply in Spanish.",
        ]
        for i, customer in enumerate(self.rng.sample(self.customers, 28)):
            text = note_texts[i % len(note_texts)]
            if text.startswith("Writes in Spanish"):
                customer["language"] = "es"
            notes.append(
                {
                    "id": f"N-{301 + i}",
                    "customer_id": customer["id"],
                    "author": self.rng.choice(specialists),
                    "created_at": iso(self.now - timedelta(days=self.rng.randint(20, 400))),
                    "body": text,
                }
            )
        return tickets, notes

    # ---- output ----------------------------------------------------------------------

    def run(self) -> dict[str, object]:
        self.make_customers()
        self.make_archetypes()
        self.make_background()
        self.assign_ids()
        tickets, notes = self.make_tickets()
        return {
            "products": self.catalog,
            "customers": self.customers,
            "orders": self.orders,
            "tickets": tickets,
            "customer_notes": notes,
            "archetypes": {
                "orders": {name: [o["id"] for o in orders] for name, orders in sorted(self.archetypes.items())},
                "customers": self.customer_sets,
                "generated_for": iso(self.now),
            },
        }


def generate() -> dict[str, object]:
    return Generator().run()


def write(out_dir: Path = OUT_DIR) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in generate().items():
        (out_dir / f"{name}.json").write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    write()
    data = generate()
    print({k: len(v) for k, v in data.items() if isinstance(v, list)}, "archetypes:", len(data["archetypes"]["orders"]))
