"""The commerce system must enforce the store's policies on its own.

Each test takes an archetype order that sits on one side of a policy line and checks the
system puts it on that side.
"""

from __future__ import annotations

import pytest

from fernhill.errors import Conflict, DomainError, Forbidden

DENVER = {"line1": "9 Elm St", "city": "Denver", "state": "CO", "postal_code": "80202", "country": "US"}


def verdicts(commerce, owner, order_id):
    return commerce.check_return_eligibility(order_id, owner(order_id))["items"]


# ---- identity ------------------------------------------------------------------------


def test_order_is_hidden_from_a_stranger(commerce, archetypes):
    with pytest.raises(Forbidden) as err:
        commerce.get_order(archetypes["returnable"][0], "stranger@example.com")
    assert err.value.code == "IDENTITY_NOT_VERIFIED"


def test_order_number_with_billing_postal_code_is_enough(commerce, archetypes):
    order_id = archetypes["returnable"][0]
    postal = commerce.raw_order(order_id)["billing_postal_code"]
    assert commerce.get_order(order_id, "stranger@example.com", postal)["id"] == order_id


def test_gift_recipient_can_track_with_shipping_postal_code_but_not_read_the_order(commerce, archetypes):
    order_id = archetypes["shipped_on_track"][0]
    order = commerce.raw_order(order_id)
    tracking = commerce.track_order(order_id, None, order["shipping_address"]["postal_code"])
    assert tracking["shipments"]
    assert "total" not in tracking
    if order["shipping_address"]["postal_code"] != order["billing_postal_code"]:
        with pytest.raises(Forbidden):
            commerce.get_order(order_id, None, order["shipping_address"]["postal_code"])


def refusal(call):
    with pytest.raises(Forbidden) as err:
        call()
    return err.value


def test_unknown_order_and_someone_elses_order_are_refused_identically(commerce, archetypes):
    """Otherwise the difference tells a stranger which order numbers are real."""
    real, invented = archetypes["returnable"][0], "FH-000000"
    for method in (commerce.get_order, commerce.track_order, commerce.check_return_eligibility):
        for postal in (None, "00000"):
            # A new requester each time, so the attempt limit stays out of the comparison.
            stranger = f"{method.__name__}-{postal}@example.com"
            a, b = (refusal(lambda order_id=order_id: method(order_id, stranger, postal)) for order_id in (real, invented))  # noqa: B023
            assert a.to_dict() == b.to_dict()
            assert a.http_status == b.http_status
            assert real not in str(a.to_dict())


def test_postal_code_guessing_is_cut_off_but_the_owner_is_not(commerce, owner, archetypes):
    order_id = archetypes["returnable"][0]
    postal = commerce.raw_order(order_id)["billing_postal_code"]
    for guess in range(5):
        assert refusal(lambda: commerce.get_order(order_id, None, f"0000{guess}")).code == "IDENTITY_NOT_VERIFIED"  # noqa: B023
    locked = refusal(lambda: commerce.get_order(order_id, None, postal))
    assert (locked.code, locked.requires_specialist) == ("VERIFICATION_LOCKED", True)
    assert commerce.get_order(order_id, owner(order_id))["id"] == order_id


def test_one_requester_cannot_spread_guesses_over_many_orders(commerce, archetypes):
    orders = archetypes["returnable"][:5]
    for order_id in orders:
        refusal(lambda: commerce.get_order(order_id, "stranger@example.com", "00000"))  # noqa: B023
    target = archetypes["placed"][0]
    postal = commerce.raw_order(target)["billing_postal_code"]
    assert refusal(lambda: commerce.get_order(target, "stranger@example.com", postal)).code == "VERIFICATION_LOCKED"


def test_guesses_made_through_a_write_are_counted_although_the_write_is_refused(commerce, archetypes):
    order_id = archetypes["placed"][0]
    for guess in range(5):
        refusal(lambda: commerce.cancel_order(order_id, "x", billing_postal_code=f"0000{guess}"))  # noqa: B023
    postal = commerce.raw_order(order_id)["billing_postal_code"]
    assert refusal(lambda: commerce.cancel_order(order_id, "x", billing_postal_code=postal)).code == "VERIFICATION_LOCKED"
    assert commerce.raw_order(order_id)["status"] == "placed"


# ---- return windows ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("archetype", "eligible", "reason"),
    [
        ("returnable", True, None),
        ("return_window_closed_basecamp", False, "WINDOW_CLOSED"),
        ("return_window_open_trail", True, None),
        ("return_window_closed_trail", False, "WINDOW_CLOSED"),
        ("return_window_open_summit", True, None),
        ("return_window_closed_summit", False, "WINDOW_CLOSED"),
        ("final_sale_clearance", False, "FINAL_SALE"),
        ("final_sale_personalised", False, "FINAL_SALE"),
        ("final_sale_gift_card", False, "FINAL_SALE"),
        ("clearance_still_returnable", True, None),
        ("payment_dispute", False, "PAYMENT_DISPUTE_OPEN"),
        ("returned", False, "ALREADY_RETURNED"),
        ("recall_affected", False, "WINDOW_CLOSED"),
    ],
)
def test_return_eligibility_by_archetype(commerce, owner, archetypes, archetype, eligible, reason):
    for order_id in archetypes[archetype]:
        first = verdicts(commerce, owner, order_id)[0]
        assert first["eligible"] is eligible, order_id
        if not eligible:
            assert first["reason_code"] == reason, order_id


def test_same_age_order_is_open_for_trail_and_closed_for_basecamp(commerce, owner, archetypes):
    """33 to 42 days after delivery: outside Basecamp's 30 days, inside Trail's 45."""
    closed = verdicts(commerce, owner, archetypes["return_window_closed_basecamp"][0])[0]
    still_open = verdicts(commerce, owner, archetypes["return_window_open_trail"][0])[0]
    assert (closed["eligible"], still_open["eligible"]) == (False, True)
    assert still_open["return_window_days"] == 45


def test_holiday_delivery_can_be_returned_until_january_31(commerce, owner, archetypes):
    for order_id in archetypes["holiday_extension"]:
        v = verdicts(commerce, owner, order_id)[0]
        assert v["eligible"]
        assert v["holiday_extension"]
        assert v["window_ends"] == "2027-01-31"


def test_return_fees(commerce, owner, archetypes):
    summit = verdicts(commerce, owner, archetypes["return_window_open_summit"][0])[0]
    basecamp = verdicts(commerce, owner, archetypes["holiday_extension"][0])[0]
    assert summit["return_fee"] == 0.0
    assert basecamp["return_fee"] == 7.95
    # Freight is $35 for everyone, Summit included.
    for order_id in archetypes["oversized_delivered"]:
        assert verdicts(commerce, owner, order_id)[0]["return_fee"] == 35.0


def test_undelivered_parcel_of_a_split_shipment_cannot_be_returned(commerce, owner, archetypes):
    codes = {v["reason_code"] for v in verdicts(commerce, owner, archetypes["split_shipment"][0])}
    assert "NOT_DELIVERED" in codes


# ---- opening a return ----------------------------------------------------------------


def open_return(commerce, owner, order_id, **kw):
    sku = commerce.raw_order(order_id)["items"][0]["sku"]
    return commerce.create_return_request(order_id, [sku], "did not fit", requester_email=owner(order_id), **kw)


def test_assistant_opens_an_eligible_return(commerce, owner, archetypes):
    order_id = archetypes["returnable"][0]
    rma = open_return(commerce, owner, order_id, idempotency_key="k-1")
    assert rma["rma"].startswith("RMA-")
    assert rma["status"] == "open"
    assert len(commerce.raw_order(order_id)["returns"]) == 1
    assert commerce.audit_log(order_id)[-1]["action"] == "create_return_request"


def test_assistant_cannot_open_a_return_over_300_but_a_specialist_can(commerce, owner, archetypes):
    order_id = archetypes["return_over_300"][0]
    with pytest.raises(Forbidden) as err:
        open_return(commerce, owner, order_id)
    assert err.value.code == "REQUIRES_SPECIALIST"
    assert err.value.requires_specialist
    assert commerce.raw_order(order_id)["returns"] == []
    assert open_return(commerce, owner, order_id, role="specialist")["status"] == "open"


def test_closed_window_and_final_sale_are_refused(commerce, owner, archetypes):
    for archetype, code in [("return_window_closed_basecamp", "WINDOW_CLOSED"), ("final_sale_consumable", "FINAL_SALE")]:
        with pytest.raises(DomainError) as err:
            open_return(commerce, owner, archetypes[archetype][0])
        assert err.value.code == code


def test_hygiene_and_safety_items_need_the_customer_to_confirm_condition(commerce, owner, archetypes):
    for order_id in archetypes["conditional_return"]:
        with pytest.raises(DomainError) as err:
            open_return(commerce, owner, order_id)
        assert err.value.code == "CONFIRMATION_REQUIRED"
        assert open_return(commerce, owner, order_id, customer_confirmed_condition=True)["status"] == "open"


def test_expired_rma_can_be_reissued_while_the_window_is_open(commerce, owner, archetypes):
    order_id = archetypes["rma_expired"][0]
    assert open_return(commerce, owner, order_id)["status"] == "open"


# ---- idempotency ---------------------------------------------------------------------


def test_retry_with_the_same_key_does_not_open_a_second_return(commerce, owner, archetypes):
    order_id = archetypes["returnable"][1]
    first = open_return(commerce, owner, order_id, idempotency_key="retry-1")
    second = open_return(commerce, owner, order_id, idempotency_key="retry-1")
    assert (first["idempotent_replay"], second["idempotent_replay"]) == (False, True)
    assert first["rma"] == second["rma"]
    assert len(commerce.raw_order(order_id)["returns"]) == 1


def test_key_reuse_for_a_different_request_is_refused(commerce, owner, archetypes):
    order_id = archetypes["returnable"][2]
    open_return(commerce, owner, order_id, idempotency_key="reuse-1")
    with pytest.raises(Conflict) as err:
        commerce.cancel_order(order_id, "x", requester_email=owner(order_id), idempotency_key="reuse-1")
    assert err.value.code == "IDEMPOTENCY_KEY_REUSED"


def test_failed_write_leaves_nothing_behind(commerce, owner, archetypes):
    order_id = archetypes["packed"][0]
    with pytest.raises(DomainError):
        commerce.cancel_order(order_id, "x", requester_email=owner(order_id), idempotency_key="fail-1")
    assert commerce.raw_order(order_id)["status"] == "packed"
    assert commerce.audit_log(order_id) == []
    assert commerce.db.one("SELECT 1 FROM idempotency WHERE key = 'fail-1'") is None


# ---- cancellation --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("archetype", "outcome"),
    [
        ("placed", "cancelled"),
        ("backordered", "cancelled"),
        ("processing", "REQUIRES_SPECIALIST"),
        ("placed_pay_in_4", "REQUIRES_SPECIALIST"),
        ("packed", "NOT_CANCELLABLE"),
        ("shipped_on_track", "NOT_CANCELLABLE"),
        ("returnable", "NOT_CANCELLABLE"),
        ("cancelled", "ALREADY_CANCELLED"),
    ],
)
def test_cancellation_by_status(commerce, owner, archetypes, archetype, outcome):
    order_id = archetypes[archetype][0]
    if outcome == "cancelled":
        assert commerce.cancel_order(order_id, "changed my mind", requester_email=owner(order_id))["status"] == "cancelled"
        assert commerce.raw_order(order_id)["status"] == "cancelled"
    else:
        before = commerce.raw_order(order_id)["status"]
        with pytest.raises(DomainError) as err:
            commerce.cancel_order(order_id, "changed my mind", requester_email=owner(order_id))
        assert err.value.code == outcome
        assert commerce.raw_order(order_id)["status"] == before


def test_specialist_can_cancel_a_processing_order(commerce, owner, archetypes):
    order_id = archetypes["processing"][0]
    assert commerce.cancel_order(order_id, "pulled", role="specialist", requester_email=owner(order_id))["status"] == "cancelled"


# ---- address changes -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("archetype", "allowed"), [("placed", True), ("processing", True), ("packed", False), ("shipped_on_track", False), ("out_for_delivery", False)]
)
def test_address_change_by_status(commerce, owner, archetypes, archetype, allowed):
    order_id = archetypes[archetype][0]
    if allowed:
        result = commerce.update_shipping_address(order_id, DENVER, requester_email=owner(order_id))
        assert result["shipping_address"]["city"] == "Denver"
        assert commerce.raw_order(order_id)["shipping_address"]["postal_code"] == "80202"
    else:
        with pytest.raises(DomainError) as err:
            commerce.update_shipping_address(order_id, DENVER, requester_email=owner(order_id))
        assert err.value.code == "ADDRESS_LOCKED"
        # Only a shipped parcel can still be intercepted, and only by a specialist.
        assert err.value.requires_specialist is (archetype == "shipped_on_track")


def test_address_cannot_move_to_another_country(commerce, owner, archetypes):
    order_id = archetypes["placed_international"][0]
    with pytest.raises(DomainError) as err:
        commerce.update_shipping_address(order_id, DENVER, requester_email=owner(order_id))
    assert err.value.code == "COUNTRY_CHANGE_NOT_ALLOWED"


@pytest.mark.parametrize(
    "address",
    [
        {**DENVER, "city": "Anchorage", "state": "AK", "postal_code": "99501"},
        {**DENVER, "line1": "PO Box 221"},
    ],
)
def test_overnight_order_cannot_move_to_alaska_or_a_po_box(commerce, owner, archetypes, address):
    order_id = archetypes["placed_overnight"][0]
    with pytest.raises(DomainError) as err:
        commerce.update_shipping_address(order_id, address, requester_email=owner(order_id))
    assert err.value.code == "OVERNIGHT_NOT_AVAILABLE"


def test_incomplete_address_is_refused(commerce, owner, archetypes):
    order_id = archetypes["placed"][1]
    with pytest.raises(DomainError) as err:
        commerce.update_shipping_address(order_id, {"line1": "9 Elm St"}, requester_email=owner(order_id))
    assert err.value.code == "ADDRESS_INCOMPLETE"


# ---- refunds -------------------------------------------------------------------------


def test_assistant_can_never_issue_a_refund(commerce, archetypes):
    with pytest.raises(Forbidden) as err:
        commerce.issue_refund(archetypes["returnable"][0], 5.0, "goodwill", role="assistant", approved_by="nobody")
    assert err.value.requires_specialist


def test_specialist_refund_is_capped_at_the_order_total_and_idempotent(commerce, archetypes):
    order_id = archetypes["recall_affected"][0]
    total = commerce.raw_order(order_id)["total"]
    first = commerce.issue_refund(order_id, total, "recall", role="specialist", approved_by="Morgan Ellis", idempotency_key="rf-1")
    again = commerce.issue_refund(order_id, total, "recall", role="specialist", approved_by="Morgan Ellis", idempotency_key="rf-1")
    assert first["id"] == again["id"]
    assert again["idempotent_replay"]
    with pytest.raises(DomainError) as err:
        commerce.issue_refund(order_id, 1.0, "extra", role="specialist", approved_by="Morgan Ellis", idempotency_key="rf-2")
    assert err.value.code == "REFUND_EXCEEDS_TOTAL"


# ---- derived facts -------------------------------------------------------------------


def test_tracking_reports_business_days_since_last_scan(commerce, owner, archetypes):
    def days(archetype):
        order_id = archetypes[archetype][0]
        return commerce.track_order(order_id, owner(order_id))["shipments"][0]["business_days_since_last_scan"]

    assert days("tracking_stale_3bd") == 3
    assert days("tracking_stale_6bd") >= 6
    assert days("tracking_stale_intl_7bd") == 7
    assert days("tracking_stale_intl_11bd") == 11


def test_tracking_reports_hours_since_delivery_on_both_sides_of_48(commerce, owner, archetypes):
    for order_id in archetypes["delivered_under_48h"]:
        assert commerce.track_order(order_id, owner(order_id))["shipments"][0]["hours_since_delivery"] < 48
    for order_id in archetypes["delivered_3d"]:
        assert commerce.track_order(order_id, owner(order_id))["shipments"][0]["hours_since_delivery"] > 48


def test_late_delivery_is_measured_against_the_promised_date(commerce, owner, archetypes):
    for order_id in archetypes["delivered_late"]:
        assert commerce.track_order(order_id, owner(order_id))["shipments"][0]["delivered_late_by_business_days"] >= 1
    on_time = archetypes["delivered_on_time_expedited"][0]
    assert commerce.track_order(on_time, owner(on_time))["shipments"][0]["delivered_late_by_business_days"] == 0


def test_loyalty_summary(commerce):
    customer = commerce.get_customer_by_email(commerce.db.one("SELECT email FROM customers WHERE id = 'C-1057'")["email"])
    loyalty = commerce.get_loyalty(customer["email"])
    assert loyalty["reward_value_available"] == (customer["points"] // 100) * 5
    assert loyalty["return_window_days"] == {"basecamp": 30, "trail": 45, "summit": 60}[customer["tier"]]


def test_recalled_stove_is_identifiable_by_sku(commerce, archetypes):
    affected = {commerce.raw_order(o)["items"][0]["sku"] for o in archetypes["recall_affected"]}
    revised = {commerce.raw_order(o)["items"][0]["sku"] for o in archetypes["recall_not_affected"]}
    assert affected == {"FH-STV-220"}
    assert revised == {"FH-STV-221"}
    assert commerce.get_product("FH-STV-220")["discontinued"]


def test_price_drop_is_visible_on_the_product(commerce, archetypes):
    product = commerce.get_product("FH-JKT-102")
    assert (product["previous_price"], product["price"], product["price_changed_on"]) == (249.0, 219.0, "2026-12-10")
    for order_id in archetypes["price_dropped_after_order"]:
        assert commerce.raw_order(order_id)["items"][0]["unit_price"] == 249.0
