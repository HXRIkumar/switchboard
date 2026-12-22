import json

from switchboard_bench.humans import close, compare, conversation, judge, read, seen_before


def test_a_chat_becomes_questions_with_the_agents_own_actions_as_answers():
    chat = {
        "convo_id": 7,
        "original": [["customer", "Hi, I am Joyce Wu"], ["action", "Account pulled up"], ["agent", "Hello!"], ["action", "Searching"]],
        "delexed": [
            {"targets": ["x", None, None, [], -1]},
            {"targets": ["x", "take_action", "pull-up-account", ["joyce wu"], -1]},
            {"targets": ["x", None, None, [], -1]},
            {"targets": ["x", "take_action", "search-faq", [], -1]},
        ],
    }
    m = conversation(chat, "RULES")["messages"]
    assert [x["role"] for x in m] == ["system", "user", "assistant", "user", "assistant"]
    assert m[1]["content"].startswith("customer: Hi, I am Joyce Wu")
    assert "Account pulled up" not in str(m)  # the action's own text would give the answer away
    assert json.loads(m[2]["content"]) == {"action": "pull-up-account", "values": ["joyce wu"]}


def test_an_answer_is_read_the_way_it_was_meant():
    assert read('{"action": "Pull-up-account", "values": ["Joyce  Wu "]}') == ("pull-up-account", ["joyce wu"])
    assert read('Sure! {"action": "search-faq", "values": []}') == ("search-faq", [])
    assert read('{"action": "membership", "values": "gold"}') == ("membership", ["gold"])
    assert read("I do not know") == ("", [])


def test_details_that_nobody_could_know_are_not_counted():
    assert judge(("select-faq", ["boots_other_2"]), ("select-faq", ["boots_other_1"])) == (True, True)
    assert judge(("offer-refund", ["40"]), ("offer-refund", ["14"])) == (True, False)
    assert judge(("offer-refund", ["40"]), ("send-link", ["40"])) == (False, False)
    assert judge(("verify-identity", ["ann", "15225"]), ("verify-identity", ["15225", "ann"])) == (True, True)  # no fixed order


def test_the_forgiving_judge_forgives_spelling_but_not_numbers():
    same = [("49.00", "49"), ("534 477 2478", "534-477-2478"), ("tommy hilfinger shirt", "tommy hilfiger shirt"), ("chole zhang", "chloe zhang")]
    other = [("199", "100"), ("0514280290", "051480290"), ("nucnesksyq1", "nuceskysq1"), ("paypal", "credit card"), ("9", "9 days")]
    assert all(close(("a", [x]), ("a", [y])) for x, y in same)
    assert not any(close(("a", [x]), ("a", [y])) for x, y in other)
    assert close(("a", ["ann", "1"]), ("a", ["1", "ann"]))
    assert not close(("a", ["ann", "1"]), ("a", ["ann"]))
    assert not close(("a", []), ("b", []))


def test_models_are_compared_on_the_chats_both_answered(tmp_path):
    def write(name, right):
        rows = [
            {"chat": str(c), "right": ["pay", ["1"]], "answer": ["pay", ["1" if c in right else "2"]]} for c in range(20 if name == "old" else 10)
        ]
        (tmp_path / name).write_text(json.dumps({"model": name, "results": rows}))
        return tmp_path / name

    got = compare([write("old", {0, 1}), write("new", set(range(10)))], draws=200)
    assert got["old"]["both"][0] == 0.1
    assert got["new"]["both minus old"][0] == 0.8  # on the ten chats that both answered
    assert got["new"]["both minus old"][1] > 0


def test_text_that_also_occurs_in_training_is_found(tmp_path):
    def chats(name, *texts):
        rows = [{"id": f"{name}/{i}", "messages": [{"role": "user", "content": t}]} for i, t in enumerate(texts)]
        (tmp_path / name).write_text("".join(json.dumps(r) + "\n" for r in rows))
        return tmp_path / name

    stock = "your refund will be on your card in five to seven days thank you for your patience"
    shares = seen_before(
        chats("train", f"hello {stock}"), chats("test", stock, "a completely different chat about boots that nobody has ever had before in this shop")
    )
    assert shares == {"test/0": 1.0, "test/1": 0.0}
