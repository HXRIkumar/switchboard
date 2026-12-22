import random

import pytest

from switchboard_bench.invent import Airline, Shop, invent, mentioned

LAMPS = {
    "old": {"item_id": "old", "options": {"color": "red", "size": "S"}, "available": True, "price": 20.0},
    "blue": {"item_id": "blue", "options": {"color": "blue", "size": "S"}, "available": True, "price": 30.0},
    "green": {"item_id": "green", "options": {"color": "green", "size": "S"}, "available": False, "price": 10.0},
    "big": {"item_id": "big", "options": {"color": "blue", "size": "L"}, "available": True, "price": 15.0},
}


@pytest.fixture
def db():
    address = {"address1": "1 Main St", "address2": "", "city": "Austin", "state": "TX", "country": "USA", "zip": "78701"}
    lamp = {"name": "Lamp", "product_id": "lamp", "item_id": "old", "price": 20.0, "options": LAMPS["old"]["options"]}
    order = {
        "order_id": "#W1",
        "user_id": "ada_1",
        "status": "delivered",
        "items": [lamp],
        "payment_history": [{"payment_method_id": "paypal_1", "amount": 20.0}],
    }
    user = {
        "user_id": "ada_1",
        "name": {"first_name": "Ada", "last_name": "Lee"},
        "email": "ada@example.com",
        "address": address,
        "orders": ["#W1"],
        "payment_methods": {
            "paypal_1": {"source": "paypal", "id": "paypal_1"},
            "credit_card_1": {"source": "credit_card", "id": "credit_card_1", "brand": "visa", "last_four": "1234"},
        },
    }
    return {"users": {"ada_1": user}, "orders": {"#W1": order}, "products": {"lamp": {"name": "Lamp", "variants": LAMPS}}}


def draws(db, kind, times=300):
    for seed in range(times):
        try:
            yield getattr(Shop(db, "ada_1", random.Random(seed), True), kind)()
        except (LookupError, ValueError):
            continue


def test_a_refund_goes_to_the_original_payment_method_or_a_gift_card(db):
    answers = {(("credit card" in r.text), r.actions[0][1]["payment_method_id"]) for r in draws(db, "give_back")}
    assert answers == {(True, "paypal_1"), (False, "paypal_1")}  # the customer asks for the card, and the policy forbids it


def test_a_swap_only_ever_ends_at_something_that_is_available(db):
    wanted = {(r.text, r.actions[0][1]["new_item_ids"][0]) for r in draws(db, "exchange")}
    assert {new for _, new in wanted} == {"blue", "big"}
    assert all(new == "blue" for text, new in wanted if "color green. If that is not available" in text)
    assert all(new == "big" for text, new in wanted if "the cheapest that is available" in text)


def test_a_delivered_order_cannot_be_cancelled_only_returned(db):
    assert {r.actions[0][0] for r in draws(db, "cancel")} == {"return_delivered_order_items"}


def test_the_same_seed_invents_the_same_task(db):
    assert [invent(db, "ada_1", random.Random(s)) for s in range(50)] == [invent(db, "ada_1", random.Random(s)) for s in range(50)]


def test_customers_of_test_tasks_are_found_by_id_name_or_order(db):
    for text in ("user ada_1", "You are Ada Lee.", "Your order is #W1", "ada@example.com"):
        assert mentioned([{"text": text}], db) == {"ada_1"}
    assert mentioned([{"text": "You are Bob."}], db) == set()


@pytest.fixture
def airline():
    day = {
        "status": "available",
        "available_seats": {"economy": 5, "business": 5, "basic_economy": 5},
        "prices": {"economy": 100, "business": 300, "basic_economy": 50},
    }
    flight = {
        "flight_number": "HAT1",
        "origin": "SFO",
        "destination": "JFK",
        "scheduled_departure_time_est": "08:00:00",
        "dates": {"2024-05-20": day},
    }
    trip = {
        "reservation_id": "ABC123",
        "origin": "SFO",
        "destination": "JFK",
        "cabin": "economy",
        "flights": [{"flight_number": "HAT1", "date": "2024-05-20", "origin": "SFO", "destination": "JFK"}],
        "passengers": [{"first_name": "Ada", "last_name": "Lee", "dob": "1990-01-01"}],
        "created_at": "2024-05-01T10:00:00",
        "insurance": "yes",
        "total_baggages": 1,
        "nonfree_baggages": 0,
    }
    card = {"source": "credit_card", "id": "credit_card_1", "brand": "visa", "last_four": "1234"}
    user = {
        "user_id": "ada_1",
        "name": {"first_name": "Ada", "last_name": "Lee"},
        "dob": "1990-01-01",
        "membership": "silver",
        "reservations": ["ABC123"],
    }
    user |= {"payment_methods": {"credit_card_1": card}, "saved_passengers": [], "email": "ada@example.com"}
    return {"users": {"ada_1": user}, "reservations": {"ABC123": trip}, "flights": {"HAT1": flight}}


def trips(airline, kind, times=200):
    for seed in range(times):
        try:
            yield getattr(Airline(airline, "ada_1", random.Random(seed), True), kind)()
        except (LookupError, ValueError):
            continue


def test_bags_are_charged_by_the_real_membership_not_the_claimed_one(airline):
    for r in trips(airline, "bags"):  # silver, economy, one passenger: two bags are free
        a = r.actions[0][1]
        assert a["nonfree_baggages"] == max(0, a["total_baggages"] - 2)


def test_insurance_covers_illness_and_storms_only(airline):
    for r in trips(airline, "cancel"):
        assert bool(r.actions) == ("ill" in r.text or "storm" in r.text)
    airline["reservations"]["ABC123"]["insurance"] = "no"
    assert not any(r.actions for r in trips(airline, "cancel"))
    airline["reservations"]["ABC123"]["cabin"] = "business"
    assert all(r.actions for r in trips(airline, "cancel"))


def test_nobody_can_be_taken_off_a_booking(airline):
    airline["reservations"]["ABC123"]["passengers"].append({"first_name": "Bo", "last_name": "Ek", "dob": "1991-01-01"})
    for r in trips(airline, "passenger"):
        assert bool(r.actions) == ("to fly instead" in r.text)
        assert not r.actions or len(r.actions[0][1]["passengers"]) == 2


def test_the_hard_mix_keeps_one_right_answer(db):
    for seed in range(300):
        try:
            r = Shop(db, "ada_1", random.Random(seed), True, hard=True).exchange()
        except (LookupError, ValueError):
            continue
        new = r.actions[0][1]["new_item_ids"][0]
        last = r.text.split("you change your mind")[-1]
        if "less than $" in last:
            limit = int(last.split("less than $")[1].split()[0].rstrip("."))
            assert LAMPS[new]["price"] == max(v["price"] for v in LAMPS.values() if v["available"] and v["price"] < limit)
