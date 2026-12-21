"""One change to the simulated customer, the same for every agent.

τ²-bench tells its voice customer not to hang up before a promised action is done. Its text customer
is not told, and with our model it sometimes wrote "yes, please go ahead" and ended the conversation
in the same message, so that no agent could have solved the task. The text customer now gets the same
two sentences. They are copied from the benchmark's voice prompt.
"""

from __future__ import annotations

from typing import Any

RULES = (
    "- **Do not end the conversation prematurely.** Agreeing to an action is not the same as the action being completed. "
    "If the agent offers to do something (e.g., cancel an order, process a refund), wait for the agent to confirm it is done before ending the conversation.\n"
    "- **Before ending the conversation, verify that ALL items in your scenario instructions have been addressed.** "
    "If your instructions include multiple requests, questions, or tasks, make sure every single one has been completed — "
    "do not stop after only some of them are resolved.\n"
)
SECTION = "## Task Completion\n"


def patient(guidelines: str) -> str:
    if guidelines.count(SECTION) != 1:
        raise ValueError("the customer's instructions have changed upstream, check them before running")
    return guidelines.replace(SECTION, SECTION + RULES)


def install() -> None:
    from tau2.user import user_simulator

    original = user_simulator.simulation_guidelines
    if getattr(original, "patient", False):
        return

    def simulation_guidelines(*args: Any, **kwargs: Any) -> str:
        return patient(original(*args, **kwargs))

    simulation_guidelines.patient = True
    user_simulator.simulation_guidelines = simulation_guidelines
