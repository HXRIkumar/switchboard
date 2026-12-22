from switchboard_bench.readme import BASE, OURS, render


def run(value, **fields):
    scores = {k: {"value": value, "interval": [value - 0.1, value + 0.1]} for k in ("1", "2", "3", "4")}
    return {
        "commit": "abcdef1234", "tasks": 100, "conversations": 400, "broken": 0, "usd_per_conversation": 0.003, "usd_by_part": {"agent": 0.001}, "pass_hat": scores,
        "pass_hat_by_domain": dict.fromkeys(("retail", "airline", "telecom"), scores),
        "failures": {"retail": {"gave_up": 3, "wrong_action": 1}, "telecom": {"gave_up": 5}}, **fields,
    }  # fmt: skip


def results(ours):
    return {"runs": {BASE: run(0.6), OURS: ours}, "differences": {f"{OURS} minus {BASE}": {k: [0.1, -0.02, 0.2] for k in ("1", "2", "3", "4")}}}


def test_the_table_reports_what_was_measured_even_when_it_is_not_flattering():
    table = render(results(run(0.55, usd_by_part={"agent": 0.002})))
    assert "| 60.0% (50% to 70%) | **55.0% (45% to 65%)** | +10.0 points (-2.0 to +20.0) |" in table
    assert "| Retail, pass^1 | 60.0% | 55.0% | -5.0 points |" in table
    assert "8 of 9 failures" in table
    assert "2.0x" in table
    assert "abcdef1" in table


def test_broken_attempts_are_mentioned():
    assert "3 attempts broke" in render(results(run(0.7, broken=3)))
    assert "broke" not in render(results(run(0.7)))
