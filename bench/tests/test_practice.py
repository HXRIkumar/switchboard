from switchboard_bench.guard import same
from switchboard_bench.practice import PARTIAL, by_task, credit, lessons, next_tasks, summary, worth


def sim(task="1", trial=0, reward=0.0, changes=(), ended="user_stop"):
    checks = [{"action_match": match, "tool_type": "write", "action": {"name": "pay", "arguments": {}}} for match in changes]
    checks.append({"action_match": True, "tool_type": "read", "action": {"name": "get_order", "arguments": {}}})
    info = {"reward": reward, "action_checks": checks}
    told = [{"role": "assistant", "content": "Hi"}, {"role": "user", "content": "Hello"}, {"role": "assistant", "content": "Bye"}]
    return {"run": "rl-0", "domain": "retail", "task_id": task, "trial": trial, "termination_reason": ended, "reward_info": info, "messages": told}


def attempt(*orders, expected=("A", "B"), refused=()):
    """The agent greets, looks up and changes each order in turn, and says goodbye. A lower-case order is changed wrongly."""
    messages = [{"role": "assistant", "content": "Hi"}]
    for n, order in enumerate(orders):
        messages.append({"role": "assistant", "content": f"Shall I change {order}?"})
        arguments = {"order_id": order.upper(), "payment": "right" if order.isupper() else "wrong"}
        messages.append({"role": "assistant", "tool_calls": [{"id": str(n), "name": "change_order", "arguments": arguments}]})
        messages.append({"role": "tool", "id": str(n), "content": "", "error": order in refused})
    messages.append({"role": "assistant", "content": "Bye"})
    right = [o for o in orders if o not in refused]
    checks = [
        {"action": {"name": "change_order", "arguments": {"order_id": e, "payment": "right"}}, "tool_type": "write", "action_match": e in right}
        for e in expected
    ]
    info = {"reward": float(sorted(right) == sorted(expected)), "action_checks": checks}
    return {"run": "r", "domain": "retail", "task_id": "1", "trial": 0, "termination_reason": "user_stop", "reward_info": info, "messages": messages}


def test_a_solved_problem_is_worth_more_than_any_unsolved_one():
    assert worth(sim(reward=1.0)) == 1.0
    assert worth(sim(changes=(True, True))) == PARTIAL  # every expected change was made, and something else went wrong
    assert worth(sim(changes=(True, False))) == PARTIAL / 2
    assert worth(sim()) == 0.0  # looking things up earns nothing


def test_a_mistake_does_not_punish_what_went_right_before_it():
    good, second_wrong = credit([attempt("A", "B"), attempt("A", "b")])
    greeting_to_a, about_b, goodbye = slice(0, 3), slice(3, 5), slice(5, 6)
    assert set(second_wrong[about_b]) != set(second_wrong[greeting_to_a])
    assert max(second_wrong[about_b]) < min(second_wrong[greeting_to_a]) < 0  # the whole conversation failed, so all of it loses a little
    assert min(good[about_b]) > max(good[greeting_to_a]) > 0
    assert good[goodbye] == good[greeting_to_a][:1]


def test_a_change_that_was_never_tried_counts_against_what_came_instead():
    _, gave_up = credit([attempt("A", "B"), attempt("A")])
    assert gave_up[-1] < gave_up[0] < 0


def test_a_change_nobody_expected_counts_against_the_messages_that_led_to_it():
    clean, extra = credit([attempt("A", "B"), attempt("A", "B", "C")])
    assert min(extra) == extra[5] == extra[6]
    assert extra[0] > extra[5]
    assert min(clean) > 0


def test_a_call_that_the_shop_refused_changed_nothing():
    first, tried_again = credit([attempt("A", "B"), attempt("A", "x", "B", refused=("x",))])
    assert set(first) == set(tried_again) == {0.0}


def test_weights_of_one_task_sum_to_zero_for_every_change():
    weights = credit([attempt("A", "B"), attempt("A", "b"), attempt("a", "B"), attempt("a", "b")])
    for part in (slice(1, 3), slice(3, 5)):  # the messages about A, and those about B
        assert abs(sum(sum(w[part]) for w in weights)) < 1e-9


def test_items_may_be_listed_in_any_order():
    assert same({"item_ids": ["1", "2"], "new_item_ids": ["3", "4"]}, {"item_ids": ["2", "1"], "new_item_ids": ["4", "3"]})
    assert not same({"item_ids": ["1", "2"], "new_item_ids": ["3", "4"]}, {"item_ids": ["1", "2"], "new_item_ids": ["4", "3"]})


def test_nothing_is_learned_from_a_task_that_always_goes_the_same_way():
    assert lessons([sim(trial=t, reward=1.0) for t in range(4)] + [sim("2", trial=t) for t in range(4)]) == []


def test_without_expected_changes_the_whole_conversation_gets_the_credit():
    chosen = lessons([sim(trial=0, reward=1.0), sim(trial=1)])
    assert sorted(w for _, w in chosen) == [[-0.5, -0.5], [0.5, 0.5]]


def test_technical_failures_say_nothing_about_the_model():
    sims = [sim(trial=0, reward=1.0), sim(trial=1, ended="timeout"), sim(trial=2, ended="infrastructure_error")]
    assert lessons(sims) == []
    assert summary(sims)["left_out"] == 2


def test_the_next_round_repeats_what_is_not_reliable_yet():
    solved = [sim(str(task), trial, 1.0) for task in range(100, 300) for trial in range(2)]
    shaky = [sim("1", trial, float(trial)) for trial in range(2)]
    tasks = next_tasks(solved + shaky, "rl-0")["retail"]
    assert "1" in tasks
    assert 8 < len(tasks) < 40  # about a tenth of the 200 that are always solved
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
