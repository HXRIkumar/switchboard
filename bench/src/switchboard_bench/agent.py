"""Switchboard's idea, on a benchmark it was not written for: let the model act, and check every change.

The single agent of τ²-bench writes a tool call and it happens. Here a call that could change
something is held until it passes two checks: code looks for invented identifiers and repeated
changes, then a second reading of the policy decides whether the change is allowed, was confirmed by
the customer, and has the right arguments. A rejected call goes back to the model with the reason.
"""

from __future__ import annotations

import json
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel
from tau2.agent.llm_agent import LLMAgent
from tau2.data_model.message import AssistantMessage, MultiToolMessage, SystemMessage, ToolMessage, UserMessage
from tau2.registry import registry
from tau2.utils.llm_utils import extract_json_from_llm_response, generate

from switchboard_bench.guard import is_guarded, repeats, same, unseen_identifiers

MAX_REVISIONS = 2

INSTRUCTIONS = """You are a customer service agent. Follow the policy below exactly.

In each turn, either write a message to the customer or call a tool, never both. Write messages in plain sentences.

- Customers often ask for several things, sometimes one after another. Keep track of every one of them. Before you say goodbye, make sure each was done or clearly declined, and ask if there is anything else.
- Look things up yourself before you ask the customer or say that something is impossible. If one record does not match, check the customer's other records.
- When the exact thing is not possible, say so and offer the closest thing the policy allows.
- When a request is against the policy, decline that request and carry on with the others.
- A transfer ends the conversation, and everything still open is lost. Do everything you can do first, and ask what else is needed. Transfer only when the policy calls for it.
- State details exactly as the tools return them. Do not add doubts or conditions that the policy and the tools do not contain.

<policy>
{policy}
</policy>"""

REVIEW = """You check one action of a customer service agent before it is carried out.

<policy>
{policy}
</policy>

<tools>
{tools}
</tools>

The agent carries out one action at a time. Judge this action alone. Other things the customer asked for are done in later steps, so never reject because they are still open. The only exception is a tool that works once per record: then everything the customer wants changed on that record has to be in this call.

Read the conversation, then the proposed action. Check, in this order:
1. Which record does the action change? Take its details from the tool result for that record, not from another record with similar details.
2. Does the policy allow this action on it? Check every condition against tool results, not against what the customer claims.
3. Where the policy requires the customer's confirmation: were these details put to them, and did they agree? Agreement in their own words is enough, and it can cover several actions at once.
4. Do the arguments match what they agreed to and what the tool results show?

Reject only for a definite violation, and quote the policy line or tool result it conflicts with. If you are unsure, approve.
Answer with JSON only: {{"reasoning": "<two sentences at most>", "verdict": "approve" or "reject", "problem": "<what is wrong, and the correct next step, or empty>"}}"""

TRANSFER_REVIEW = """A customer service agent wants to hand the conversation to a person. That ends it, and whatever is still open is lost.

<policy>
{policy}
</policy>

<tools>
{tools}
</tools>

Read the conversation and work through this:
1. List what the customer asked for, and what is still open.
2. For each open point, list every step the policy gives for it that applies here, in the policy's order. Mark a step done only if the conversation shows it was carried out and what came of it. A step that was done before something else changed may need to be repeated.
3. A request the policy forbids is not a reason for a transfer, unless the policy says so. It should be declined, and the rest carried on with.

Approve only if the policy calls for a transfer now and no applicable step is left. A customer who asks for a person, or is annoyed, does not change what is left to try, unless the policy says so.
Answer with JSON only: {{"reasoning": "<open points, and the steps not done yet>", "verdict": "approve" or "reject", "problem": "<the single next step the agent should take, precise enough to act on, or empty>"}}"""

TRANSFER = "transfer_to_human_agents"
MAX_REFUSED_TRANSFERS = 15  # in one conversation; after that a person takes over, whatever the review says


class Review(BaseModel):
    reasoning: str
    verdict: Literal["approve", "reject"]
    problem: str = ""


def transcript(messages: list[Any]) -> str:
    lines = []
    for m in messages:
        if isinstance(m, ToolMessage):
            lines.append(f"[tool result] {m.content}")
        elif isinstance(m, AssistantMessage | UserMessage):
            who = "agent" if isinstance(m, AssistantMessage) else "customer"
            if m.content:
                lines.append(f"[{who}] {m.content}")
            lines += [f"[{who} calls] {c.name}({json.dumps(c.arguments)})" for c in m.tool_calls or []]
    return "\n".join(lines)


CARRY_ON = "Do not transfer. Write a message that takes the customer through the next step named above."


class Models(NamedTuple):
    """Which model does what. By default one model does everything."""

    review: str
    review_args: dict[str, Any]
    second_try: str  # takes over a step after a call was held back
    second_try_args: dict[str, Any]


class GuardedAgent(LLMAgent):
    _refused_transfers = 0  # an agent object serves one conversation

    def __init__(self, *args: Any, models: Models | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.models = models or Models(self.llm, self.llm_args, self.llm, self.llm_args)

    @property
    def system_prompt(self) -> str:
        return INSTRUCTIONS.format(policy=self.domain_policy)

    def _generate_next_message(self, message, state) -> AssistantMessage:
        state.messages.extend(message.tool_messages if isinstance(message, MultiToolMessage) else [message])
        spent, events, notes = [], [], []
        for attempt in range(MAX_REVISIONS + 1):
            model, args = (self.models.second_try, self.models.second_try_args) if attempt else (self.llm, self.llm_args)
            draft = generate(
                model=model, tools=self.tools, messages=state.system_messages + state.messages + notes, call_name="agent_response", **args
            )
            spent.append(draft)
            problem, source = self._problem(draft, state.messages, spent)
            if problem is None:
                break
            calls = [{"name": c.name, "arguments": c.arguments} for c in draft.tool_calls]
            events.append({"attempt": attempt, "source": source, "calls": calls, "problem": problem})
            notes.append(  # only for this decision: it is not part of the conversation that is kept
                SystemMessage(
                    role="system", content=f"Your call {json.dumps(calls)} was NOT carried out. Problem: {problem}\nDecide again what to do next."
                )
            )
        if problem and draft.tool_calls and draft.tool_calls[0].name == TRANSFER and self._refused_transfers < MAX_REFUSED_TRANSFERS:
            # The model insists on giving up while there is something left to try. Without tools it has to go on.
            self._refused_transfers += 1
            state_of_play = [*state.system_messages, *state.messages, notes[-1], SystemMessage(role="system", content=CARRY_ON)]
            draft = generate(model=self.models.second_try, messages=state_of_play, call_name="agent_response", **self.models.second_try_args)
            spent.append(draft)
            problem = None
        # The conversation is charged for everything it took, not only for the message that was sent.
        draft.cost = sum(m.cost or 0 for m in spent)
        draft.usage = {k: sum((m.usage or {}).get(k, 0) for m in spent) for k in ("prompt_tokens", "completion_tokens")}
        draft.raw_data = {
            **(draft.raw_data or {}),
            "guard": {"events": events, "model_calls": len(spent), "sent_despite_problem": problem is not None},
        }
        return draft

    def _problem(self, draft: AssistantMessage, history: list[Any], spent: list[Any]) -> tuple[str | None, str]:
        calls = draft.tool_calls or []
        guarded = [c for c in calls if is_guarded(c.name)]
        if not guarded:
            return None, ""
        if len(calls) > 1:
            return "An action must be the only tool call in a message.", "code"
        call = guarded[0]
        seen = [m.content or "" for m in history] + [self.domain_policy]
        if invented := unseen_identifiers(call.arguments, seen):
            return f"These values appear nowhere in the conversation or the tool results: {', '.join(invented)}. Look them up.", "code"
        failed = {m.id for m in history if isinstance(m, ToolMessage) and m.error}
        done = [(c.name, c.arguments) for m in history if isinstance(m, AssistantMessage) for c in m.tool_calls or [] if c.id not in failed]
        if repeats(call.name, call.arguments, done):
            return "This exact action was already carried out in this conversation.", "code"
        return self._review(call, history, spent), "review"

    def _review(self, call, history: list[Any], spent: list[Any]) -> str | None:
        tools = "\n".join(f"- {t.name}: {t.openai_schema['function']['description']}" for t in self.tools)
        reply = generate(
            model=self.models.review,
            messages=[
                SystemMessage(
                    role="system", content=(TRANSFER_REVIEW if call.name == TRANSFER else REVIEW).format(policy=self.domain_policy, tools=tools)
                ),
                UserMessage(role="user", content=f"{transcript(history)}\n\nPROPOSED ACTION: {call.name}({json.dumps(call.arguments)})"),
            ],
            call_name="action_review",
            **self.models.review_args | ({"reasoning_effort": "medium"} if "reasoning_effort" in self.models.review_args else {}),
        )
        spent.append(reply)
        try:
            review = Review.model_validate_json(extract_json_from_llm_response(reply.content or ""))
        except ValueError:
            return None  # an unreadable review is no evidence of a problem
        return (review.problem or review.reasoning) if review.verdict == "reject" else None


class PromptOnlyAgent(GuardedAgent):
    """The same instructions without any check, to see how much of the difference is only wording."""

    def _problem(self, draft, history, spent) -> tuple[None, str]:
        return None, ""


COACH = """

<answer_key>
You already know how this conversation has to end. {changes}

Work properly all the same, as an example for a new colleague who does not have this key:
- Identify the customer, and look up every record and every product with the tools before you use anything from it.
- When a wish is about choosing between versions of a product or between flights, compare them openly in your message to the customer: what they have now, which ones fit the wish and which do not and why, what they cost, and which one it will be.
- When a request is against the policy, say which rule forbids it, and offer what is allowed.
- Put all details of a change to the customer and wait for their yes before you make it. If they change their mind before that, go along. The key already contains what they want in the end.
- Do every change in the key and no other. Items of one order go into one call, because an order can only be changed once.
- Keep your messages short: a few sentences, or a small list. After the last change, ask if there is anything else.
- The customer knows nothing about this key. Never mention it, and never use anything from it that you have not looked up or heard in the conversation.
</answer_key>"""


def alternatives(result: str) -> set[str]:
    """What could be chosen from in a tool result: the versions of a product, or the flights of a day."""
    try:
        found = json.loads(result)
    except ValueError:
        return set()
    if isinstance(found, dict) and isinstance(found.get("variants"), dict):
        return set(found["variants"])
    if isinstance(found, list) and found and all(isinstance(f, dict) and "flight_number" in f for f in found):
        return {f["flight_number"] for f in found}
    return set()


class CoachedAgent(PromptOnlyAgent):
    """Knows the right changes and shows how to get there. Its conversations are examples to learn from, never results."""

    def __init__(self, *args: Any, task: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._steps = steps = [
            (a.name, a.arguments) for a in (task.evaluation_criteria.actions or []) if is_guarded(a.name) and a.requestor == "assistant"
        ]
        self._changes = f"These are the only changes that are right, in the order in which the customer will ask for them:\n{self._listed(steps)}"
        theirs = [(a.name, a.arguments) for a in (task.evaluation_criteria.actions or []) if a.requestor == "user"]
        if theirs:  # phone support: the customer makes the changes, on their own phone
            self._changes = (
                "The problem is solved once the customer has done these steps on their phone. Guide them there along the policy's own path, "
                f"one check at a time, and have them test after each repair:\n{self._listed(theirs)}"
            )
            if steps:
                self._changes += f"\nYou yourself make these changes on the way:\n{self._listed(steps)}"
        elif not steps:
            self._changes = "No change is right here: the policy forbids what the customer asks for, or the customer does not want it in the end."

    @property
    def system_prompt(self) -> str:
        return super().system_prompt + COACH.format(changes=self._changes)

    @staticmethod
    def _listed(steps: list[tuple[str, dict]]) -> str:
        return "\n".join(f"{i}. {name}({json.dumps(arguments)})" for i, (name, arguments) in enumerate(steps, 1))

    def _unexplained(self, said: str, history: list[Any]) -> str | None:
        """A choice has to be shown, not only its result. The student sees 20 versions of a product and no key: it can learn to
        shortlist and compare, but not to guess."""
        before = "\n".join(m.content or "" for m in history if isinstance(m, AssistantMessage))
        chosen = [i for _, a in self._steps for i in a.get("new_item_ids") or []]
        chosen += [f["flight_number"] for _, a in self._steps for f in a.get("flights") or []]
        for pick in chosen:
            if pick not in said or pick in before:
                continue
            others = {
                o for m in history if isinstance(m, ToolMessage) for group in [alternatives(m.content or "")] if pick in group for o in group
            } - {pick}
            if sum(o in said for o in others) < min(2, len(others)):
                return (
                    f"You name {pick} without showing how you got there. Write the message again. For each choice, first list the two to five versions "
                    "or flights that come closest to the wish, each with its id, options, price and whether it is available. Then say which of them "
                    "fit the wish and which do not, and only then name the one that is right."
                )
        return None

    def _problem(self, draft, history, spent) -> tuple[str | None, str]:
        """Even with the key a model strays from it. A change that is not in the key is held back, so no example shows a wrong one."""
        calls = [c for c in draft.tool_calls or [] if is_guarded(c.name)]
        failed = {m.id for m in history if isinstance(m, ToolMessage) and m.error}
        logins = [t.name for t in self.tools if t.name.startswith("find_user_id")]
        known = any(c.name in logins and c.id not in failed for m in history if isinstance(m, AssistantMessage) for c in m.tool_calls or [])
        if logins and not known and any(c.name not in logins for c in draft.tool_calls or []):
            return "First identify the customer, by email or by name and zip code, with the tool for it. Ask for what is missing.", "key"
        if not calls:
            return (None, "") if draft.tool_calls else (self._unexplained(draft.content or "", history), "key")
        done = [c for m in history if isinstance(m, AssistantMessage) for c in m.tool_calls or [] if c.id not in failed]
        left = [(n, a) for n, a in self._steps if n != TRANSFER and not any(c.name == n and same(c.arguments, a) for c in done)]
        if calls[0].name == TRANSFER:
            if not left and any(n == TRANSFER for n, _ in self._steps):
                return None, ""  # the policy really calls for a person here
            return (
                "Do not transfer. " + (f"Still to do:\n{self._listed(left)}" if left else "Everything is done, so ask if there is anything else.")
            ), "key"
        if len(calls) == 1 and any(calls[0].name == n and same(calls[0].arguments, a) for n, a in left):
            return None, ""
        todo = (
            f"Right and still to do:\n{self._listed(left)}\nIf you have told the customer something else, correct that first."
            if left
            else "Nothing is left to change."
        )
        return f"This is not one of the right changes. {todo}", "key"


def register(models: Models | None = None) -> None:
    for name, agent in {"switchboard": GuardedAgent, "prompt_only": PromptOnlyAgent, "coached": CoachedAgent}.items():
        if registry.get_agent_factory(name) is None:

            def create(tools, domain_policy, agent=agent, **kwargs):
                extra = {"task": kwargs["task"]} if agent is CoachedAgent else {}
                return agent(tools=tools, domain_policy=domain_policy, llm=kwargs["llm"], llm_args=kwargs.get("llm_args"), models=models, **extra)

            registry.register_agent_factory(create, name)
