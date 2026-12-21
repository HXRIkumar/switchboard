import os

import pytest

os.environ.setdefault("TAU2_DATA_DIR", "/nonexistent")
from tau2.user import guidelines, user_simulator

from switchboard_bench.customer import RULES, install, patient


@pytest.mark.parametrize(("text", "voice"), [(guidelines._TEXT_PLAIN, guidelines._VOICE_PLAIN), (guidelines._TEXT_TOOLS, guidelines._VOICE_TOOLS)])
def test_the_rules_are_the_benchmarks_own_and_the_text_customer_lacked_them(text, voice):
    for rule in RULES.splitlines():
        assert rule in voice.template
        assert rule not in text.template
        assert rule in patient(text.template)


def test_installing_twice_adds_the_rules_once(monkeypatch):
    monkeypatch.setattr(user_simulator, "simulation_guidelines", lambda: guidelines._TEXT_PLAIN.template)
    install()
    install()
    assert user_simulator.simulation_guidelines().count("Do not end the conversation prematurely") == 1


def test_a_changed_prompt_is_noticed():
    with pytest.raises(ValueError, match="changed upstream"):
        patient("something else")
