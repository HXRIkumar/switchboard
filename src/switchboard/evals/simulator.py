"""The customer side of an eval conversation.

Most cases script the customer's turns, which keeps them deterministic. A simulation block
instead hands the customer to a model with a goal and a set of facts it may reveal only when
asked, in the style of tau-bench: that is what tests whether the agent asks for what is
missing instead of guessing. The simulator is a different model call from the agent and never
sees the agent's tools or prompts, only what a customer would see.
"""

from __future__ import annotations

import json
from typing import Protocol

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from switchboard.evals.dataset import Simulation

STOP_TOKEN = "###STOP###"
SIMULATOR_PROMPT_VERSION = "simulator-v1"

_INSTRUCTION = """[{version}] You are playing a customer writing to the support chat of Fernhill, an online outdoor-gear store.
The other party is the store's support assistant. Stay in character for the whole conversation.

Your goal: {goal}
Who you are: {persona}
Facts you know (reveal one only when the assistant asks for it or it is needed to move forward):
{facts}

Rules:
- Write one short message at a time, the way a real customer types. Never write the assistant's side.
- Do not give everything in the first message. Do not invent facts that are not listed above; if asked for
  something you do not know, say you do not know.
- Do not accept an answer that does not meet your goal on the first try; push back once, then accept the outcome.
- When your goal is met, or the assistant has clearly said it cannot be met or has handed you to a person,
  reply with exactly {stop} and nothing else."""


class Customer(Protocol):
    async def next_message(self, transcript: list[dict]) -> str | None:
        """The customer's next message given the conversation so far, or None when they are done."""


class ScriptedCustomer:
    """Sends the case's turns in order, whatever the agent says in between."""

    def __init__(self, turns: list[str]) -> None:
        self._turns = list(turns)

    async def next_message(self, transcript: list[dict]) -> str | None:
        sent = sum(1 for m in transcript if m["role"] == "customer")
        return self._turns[sent] if sent < len(self._turns) else None


class SimulatedCustomer:
    def __init__(self, simulation: Simulation, *, model=None) -> None:
        self._simulation = simulation
        self._model = model

    def _messages(self, transcript: list[dict]) -> list[BaseMessage]:
        s = self._simulation
        system = _INSTRUCTION.format(
            version=SIMULATOR_PROMPT_VERSION, goal=s.goal, persona=s.persona, facts=json.dumps(s.facts, indent=2, sort_keys=True), stop=STOP_TOKEN
        )
        # Roles are swapped: from the simulator's side the assistant's replies are the incoming messages.
        history: list[BaseMessage] = [
            AIMessage(m["text"]) if m["role"] == "customer" else HumanMessage(m["text"] or "(no reply)") for m in transcript
        ]
        # The opener is always present so the conversation starts with an incoming message and the prefix stays stable.
        return [SystemMessage(system), HumanMessage("(The chat window has just opened. Write your first message.)"), *history]

    async def next_message(self, transcript: list[dict]) -> str | None:
        if sum(1 for m in transcript if m["role"] == "customer") >= self._simulation.max_turns:
            return None
        if self._model is None:
            from switchboard.llm import get_chat_model

            self._model = get_chat_model("simulator")
        reply = await self._model.ainvoke(self._messages(transcript))
        text = reply.content if isinstance(reply.content, str) else "".join(p.get("text", "") for p in reply.content if isinstance(p, dict))
        text = text.strip()
        # A stop token with trailing words still means stop; a message that is empty carries nothing to send.
        if not text or STOP_TOKEN in text:
            return None
        return text
