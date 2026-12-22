import json

import pytest

from switchboard_bench.sure import cut_off, measure


def answers(*pairs):
    return [{"chat": str(i), "sure": s, "both": good} for i, (s, good) in enumerate(pairs)]


def test_the_cut_off_is_the_lowest_one_that_is_right_often_enough():
    rows = answers((0.9, True), (0.8, True), (0.7, True), (0.6, False), (0.5, True), (0.4, False))
    assert cut_off(rows, 0.75) == 0.5  # 4 of 5
    assert cut_off(rows, 1.0) == 0.7


def test_answers_with_the_same_confidence_stay_together():
    assert cut_off(answers((0.9, True), (0.5, True), (0.5, False)), 0.6) == 0.5
    assert cut_off(answers((0.9, True), (0.5, True), (0.5, False)), 0.9) == 0.9


def test_no_cut_off_is_an_error():
    with pytest.raises(ValueError, match="no cut-off"):
        cut_off(answers((0.9, False)), 0.95)


def test_the_cut_off_comes_from_the_development_chats(tmp_path):
    (tmp_path / "dev").write_text(json.dumps({"results": answers((0.9, True), (0.2, False))}))
    (tmp_path / "test").write_text(json.dumps({"results": answers((0.95, True), (0.9, False), (0.5, True), (0.1, False))}))
    got = measure(tmp_path / "dev", tmp_path / "test")
    assert (got["cut_off"], got["alone"][0], got["right_when_sure"][0], got["right_when_unsure"][0]) == (0.9, 0.5, 0.5, 0.5)
    assert got["curve"][-1] == [1.0, 0.5]
