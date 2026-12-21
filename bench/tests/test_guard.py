import pytest

from switchboard_bench.guard import is_guarded, repeats, unseen_identifiers


@pytest.mark.parametrize("name", ["cancel_pending_order", "send_certificate", "refuel_data", "transfer_to_human_agents", "something_new"])
def test_anything_that_is_not_clearly_a_read_is_guarded(name):
    assert is_guarded(name)


@pytest.mark.parametrize("name", ["get_order_details", "find_user_id_by_email", "list_all_airports", "search_direct_flight", "calculate"])
def test_reads_are_not_guarded(name):
    assert not is_guarded(name)


def test_invented_identifiers_are_found_wherever_they_hide():
    seen = ["my order is W2378156", '{"payment_id": "credit_card_4421", "item_id": "1656367028"}']
    call = {"order_id": "#W2378156", "item_ids": ["1656367028", "9999999999"], "payment": {"id": "credit_card_4421"}}
    assert unseen_identifiers(call, seen) == ["9999999999"]


def test_ordinary_words_and_reasons_are_not_identifiers():
    assert unseen_identifiers({"reason": "no longer needed", "cabin": "economy", "state": "NY"}, []) == []


def test_a_repeated_change_is_recognised_whatever_the_argument_order():
    done = [("refuel_data", {"line_id": "L1", "gb": 2})]
    assert repeats("refuel_data", {"gb": 2, "line_id": "L1"}, done)
    assert not repeats("refuel_data", {"gb": 1, "line_id": "L1"}, done)
