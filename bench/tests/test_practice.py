import pytest

from switchboard_bench.practice import MAX_EACH, PARTIAL, advantages, by_task, next_tasks, summary, worth


def sim(task="1", trial=0, reward=0.0, changes=(), ended="user_stop"):
    checks = [{"action_match": match, "tool_type": "write"} for match in changes] + [{"action_match": True, "tool_type": "read"}]
    info = {"reward": reward, "action_checks": checks}
    return {"run": "rl-0", "domain": "retail", "task_id": task, "trial": trial, "termination_reason": ended, "reward_info": info}


def test_a_solved_problem_is_worth_more_than_any_unsolved_one():
    assert worth(sim(reward=1.0)) == 1.0
    assert worth(sim(changes=(True, True))) == PARTIAL  # every expected change was made, and something else went wrong
    assert worth(sim(changes=(True, False))) == PARTIAL / 2
    assert worth(sim()) == 0.0  # looking things up earns nothing


def test_attempts_are_judged_against_the_same_task_and_sum_to_zero():
    sims = [sim(trial=t, reward=float(t > 0)) for t in range(6)] + [sim("2", trial=t) for t in range(6)]
    chosen = advantages(sims)
    assert {s["task_id"] for s, _ in chosen} == {"1"}  # nothing to compare where every attempt went the same way
    above, below = [a for _, a in chosen if a > 0], [a for _, a in chosen if a < 0]
    assert len(above) == MAX_EACH
    assert below == [pytest.approx(-5 / 6)]
    assert sum(above) + sum(below) == pytest.approx(0)


def test_partial_progress_can_be_told_apart_on_a_task_that_is_never_solved():
    chosen = advantages([sim(trial=0, changes=(True, False)), sim(trial=1, changes=(False, False))])
    assert sorted(round(a, 3) for _, a in chosen) == [-0.1, 0.1]


def test_technical_failures_say_nothing_about_the_model():
    sims = [sim(trial=0, reward=1.0), sim(trial=1, ended="timeout"), sim(trial=2, ended="infrastructure_error")]
    assert advantages(sims) == []
    assert summary(sims)["left_out"] == 2


def test_the_next_round_repeats_what_is_not_reliable_yet():
    solved = [sim(str(task), trial, 1.0) for task in range(100, 300) for trial in range(2)]
    shaky = [sim("1", trial, float(trial)) for trial in range(2)]
    tasks = next_tasks(solved + shaky, "rl-0")["retail"]
    assert "1" in tasks
    assert 30 < len(tasks) < 75  # about a quarter of the 200 that are always solved
    assert len(by_task(solved)) == 200


def test_swaps_listed_in_another_order_leave_the_same_record():
    from tau2.domains.retail.data_model import Order, RetailDB, User
    from tau2.domains.retail.tools import RetailTools

    from switchboard_bench.practice import mend_shop

    def variants(*names):
        return {n: {"item_id": n, "options": {"kind": n}, "available": True, "price": float(ord(n))} for n in names}

    def item(name, product):
        return {"name": product, "product_id": product, "item_id": name, "price": float(ord(name)), "options": {"kind": name}}

    address = {"address1": "", "address2": "", "city": "", "state": "", "country": "", "zip": ""}
    card = {"source": "credit_card", "id": "credit_card_1", "brand": "visa", "last_four": "1234"}
    user = User(
        user_id="u", name={"first_name": "A", "last_name": "B"}, address=address, email="", payment_methods={"credit_card_1": card}, orders=["#W1"]
    )

    def swap(old, new):
        order = {
            "order_id": "#W1",
            "user_id": "u",
            "address": address,
            "items": [item("a", "lamp"), item("x", "desk")],
            "status": "pending",
            "fulfillments": [],
        }
        order |= {"payment_history": [{"transaction_type": "payment", "amount": 1.0, "payment_method_id": "credit_card_1"}]}
        products = {
            "lamp": {"name": "lamp", "product_id": "lamp", "variants": variants("a", "b")},
            "desk": {"name": "desk", "product_id": "desk", "variants": variants("x", "y")},
        }
        shop = RetailTools(RetailDB(products=products, users={"u": user}, orders={"#W1": Order(**order)}))
        return shop.modify_pending_order_items("#W1", old, new, "credit_card_1").model_dump()

    original = RetailTools.modify_pending_order_items
    try:
        assert swap(["a", "x"], ["b", "y"]) != swap(["x", "a"], ["y", "b"])  # if this fails, the benchmark has repaired it
        mend_shop()
        assert swap(["a", "x"], ["b", "y"]) == swap(["x", "a"], ["y", "b"])
        assert [i["options"]["kind"] for i in swap(["a", "x"], ["b", "y"])["items"]] == ["b", "y"]
    finally:
        RetailTools.modify_pending_order_items = original
