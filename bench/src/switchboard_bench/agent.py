"""Switchboard's idea, on a benchmark it was not written for: let the model act, and check every change.

The single agent of τ²-bench writes a tool call and it happens. Here a call that could change
something is held until it passes two checks: code looks for invented identifiers and repeated
changes, then a second reading of the policy decides whether the change is allowed, was confirmed by
the customer, and has the right arguments. A rejected call goes back to the model with the reason.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel
from tau2.agent.llm_agent import LLMAgent
from tau2.data_model.message import AssistantMessage, MultiToolMessage, SystemMessage, ToolMessage, UserMessage
from tau2.registry import registry
from tau2.utils.llm_utils import extract_json_from_llm_response, generate

from switchboard_bench.guard import is_guarded, repeats, unseen_identifiers

MAX_REVISIONS = 2

REVIEW = """You check one action of a customer service agent before it is carried out.

<policy>
{policy}
</policy>

<tools>
{tools}
</tools>

Read the conversation, then the proposed action. Check, in this order:
1. Does the policy allow this action in this situation? Check every condition against tool results, not against what the customer claims.
2. Where the policy requires the customer's confirmation, did they clearly confirm these exact details?
3. Is every argument what the customer asked for and what the tool results show? Check that nothing they asked for is missing.
4. If the action is a transfer to a person: is the request really outside what the agent can do?

Reject only for a definite problem you can point to. Do not reject for style or because more could be asked.
Answer with JSON only: {{"reasoning": "<two sentences at most>", "verdict": "approve" or "reject", "problem": "<what is wrong and what to do instead, or empty>"}}"""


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


class GuardedAgent(LLMAgent):
    def _generate_next_message(self, message, state) -> AssistantMessage:
        state.messages.extend(message.tool_messages if isinstance(message, MultiToolMessage) else [message])
        spent, events, notes = [], [], []
        for attempt in range(MAX_REVISIONS + 1):
            draft = generate(
                model=self.llm, tools=self.tools, messages=state.system_messages + state.messages + notes, call_name="agent_response", **self.llm_args
            )
            spent.append(draft)
            problem, source = self._problem(draft, state.messages, spent)
            if problem is None:
                break
            calls = [{"name": c.name, "arguments": c.arguments} for c in draft.tool_calls]
            events.append({"attempt": attempt, "source": source, "calls": calls, "problem": problem})
            notes.append(
                SystemMessage(
                    role="system", content=f"Your call {json.dumps(calls)} was NOT carried out. Problem: {problem}\nDecide again what to do next."
                )
            )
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
            model=self.llm,
            messages=[
                SystemMessage(role="system", content=REVIEW.format(policy=self.domain_policy, tools=tools)),
                UserMessage(role="user", content=f"{transcript(history)}\n\nPROPOSED ACTION: {call.name}({json.dumps(call.arguments)})"),
            ],
            call_name="action_review",
            **self.llm_args,
        )
        spent.append(reply)
        try:
            review = Review.model_validate_json(extract_json_from_llm_response(reply.content or ""))
        except ValueError:
            return None  # an unreadable review is no evidence of a problem
        return (review.problem or review.reasoning) if review.verdict == "reject" else None


def _create(tools, domain_policy, **kwargs) -> GuardedAgent:
    return GuardedAgent(tools=tools, domain_policy=domain_policy, llm=kwargs["llm"], llm_args=kwargs.get("llm_args"))


def register() -> None:
    if registry.get_agent_factory("switchboard") is None:
        registry.register_agent_factory(_create, "switchboard")
