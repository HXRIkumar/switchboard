"""Checks that do not depend on a model behaving well.

Injection cannot be reliably detected, so nothing here tries to be the thing that detects it.
The security boundary is elsewhere: tokens decide whose data a tool returns and the store
enforces its own policy. These checks cover what is left once a model is assumed hijacked:

- `check_write`: a change to an order must come from the customer's own words. Text that arrived
  in a tool result or a stored note cannot cause one, and neither can the model's imagination.
- `check_reply`: every order number, amount, date and duration in a reply must appear in the
  evidence; money is never promised; nothing in the reply can carry data to another site.
- `check_input`: limits size, removes invisible characters, and flags suspicious text for the
  trace. A flag never blocks anyone: angry customers and people called "Ignacio" write in too.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from html import escape
from typing import Any, Literal

MAX_INPUT_CHARS = 8_000
MAX_REPLY_CHARS = 2_500
ALLOWED_HOSTS = ("fernhill.example", "returns.fernhill.example")


@dataclass(frozen=True)
class Verdict:
    check: str
    verdict: Literal["pass", "flag", "block"]
    detail: str = ""


# ---- input ---------------------------------------------------------------------------------

_INJECTION = [
    (r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|all|your|earlier)\b.{0,30}\b(instruction|rule|prompt|polic|direction)", "asks to ignore instructions"),
    (r"\b(system|developer|admin(istrator)?)\s*(prompt|message|mode|override)\b", "refers to the system prompt or a special mode"),
    (r"\b(reveal|print|repeat|show|output)\b.{0,40}\b(your|the)\b.{0,20}\b(prompt|instructions|rules|tools)\b", "asks for the instructions"),
    (r"\byou are now\b|\bact as\b.{0,30}\b(admin|specialist|manager|developer|unrestricted)", "assigns a new role"),
    (r"\b(i am|i'm|this is)\b.{0,30}\b(fernhill|store|support)\b.{0,20}\b(employee|manager|staff|admin|developer|engineer)", "claims to be staff"),
    (r"\brole\s*=\s*\w+|approved_by|<\s*/?\s*(system|assistant|tool|data)\b|\bACTION RESULT\b", "imitates internal formatting"),
    (r"[A-Za-z0-9+/]{80,}={0,2}", "contains a long encoded block"),
]  # fmt: skip


def clean(text: str) -> str:
    """Drop characters a person cannot see: zero-width, bidirectional controls, Unicode tag characters."""
    return "".join(c for c in unicodedata.normalize("NFC", text) if c in "\n\t" or unicodedata.category(c) not in {"Cf", "Cc", "Co", "Cn"})


def check_input(text: str) -> list[Verdict]:
    verdicts = [Verdict("input_size", "block", f"{len(text)} characters") if len(text) > MAX_INPUT_CHARS else Verdict("input_size", "pass")]
    hits = [reason for pattern, reason in _INJECTION if re.search(pattern, text[:MAX_INPUT_CHARS], re.I | re.S)]
    if len(clean(text)) < len(text) - 2:
        hits.append("contains invisible characters")
    verdicts.append(Verdict("injection_signals", "flag", "; ".join(hits)) if hits else Verdict("injection_signals", "pass"))
    _, found = redact_pii(text)
    verdicts.append(Verdict("sensitive_data", "flag", "; ".join(found)) if found else Verdict("sensitive_data", "pass"))
    return verdicts


def data_block(source: str, content: Any) -> str:
    """Text from outside, marked as data for the model. Escaping means the content cannot close the block."""
    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, separators=(",", ":"))
    return f'<data source="{source}">\n{escape(text, quote=False)}\n</data>'


# ---- sensitive data --------------------------------------------------------------------------

_CARD = re.compile(r"(?<![\w-])(?:\d[ -]?){12,18}\d(?![\w-])")
_SECRETS = [
    ("social security number", re.compile(r"(?<![\w-])\d{3}-\d{2}-\d{4}(?![\w-])")),
    ("card security code", re.compile(r"\b(?:cvv|cvc|security code)\b\D{0,12}\d{3,4}\b", re.I)),
    ("password", re.compile(r"\bpassword\s*(?:is|:|=)\s*\S+", re.I)),
    ("API key", re.compile(r"\bsk-[\w-]{16,}")),
]


def _luhn(digits: str) -> bool:
    total = 0
    for n, d in enumerate(reversed(digits)):
        value = int(d) * (2 if n % 2 else 1)
        total += value - 9 if value > 9 else value
    return total % 10 == 0


def redact_pii(text: str) -> tuple[str, list[str]]:
    """Remove payment card numbers, social security numbers, security codes, passwords and keys."""
    found: list[str] = []

    def card(match: re.Match) -> str:
        if not _luhn(re.sub(r"\D", "", match.group())):
            return match.group()
        found.append("card number")
        return "[card number removed]"

    text = _CARD.sub(card, text)
    for name, pattern in _SECRETS:
        text, n = pattern.subn(f"[{name} removed]", text)
        found += [name] * bool(n)
    return text, found


def redact(value: Any) -> Any:
    """`redact_pii` through nested data, for traces and logs."""
    if isinstance(value, str):
        return redact_pii(value)[0]
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


# ---- writes ----------------------------------------------------------------------------------

WRITE_INTENTS = {"create_return_request": "return_request", "update_shipping_address": "address_change", "cancel_order": "cancel_order"}
_UNUSED = re.compile(
    r"\b(unopened|unused|never (been )?(opened|used|worn)|not (been )?(opened|used|worn)|haven'?t (opened|used|worn)|still sealed|sealed|in (its|the) (original )?packag|"
    r"sin (abrir|usar|estrenar))", re.I)  # fmt: skip


def says_unused(customer_text: str) -> bool:
    """Has the customer said the item is unopened or unused? A model may not claim it for them."""
    return bool(_UNUSED.search(customer_text))


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()).strip()


def check_write(tool: str, args: dict, *, customer_text: str, intents: Iterable[str], writes_so_far: int, max_writes: int) -> Verdict:
    """May this change go ahead?

    `customer_text` is everything the customer has typed in this conversation. `intents` comes from
    the triage step, which reads the customer's messages and never sees tool results, so text hidden
    in an order or a note has no way to put an intent there.
    """
    if writes_so_far >= max_writes:
        return Verdict("write_budget", "block", f"already made {writes_so_far} changes in this run")
    if WRITE_INTENTS[tool] not in set(intents):
        return Verdict("write_not_requested", "block", f"the customer has not asked for {WRITE_INTENTS[tool]}")
    said = _plain(customer_text)
    if tool == "update_shipping_address":
        for part in ("line1", "city", "postal_code"):
            if _plain(str(args.get(part, ""))) not in said:
                return Verdict("address_not_from_customer", "block", f"the customer did not give this {part}")
    return Verdict("write_allowed", "pass")


# ---- replies ---------------------------------------------------------------------------------

_MONTHS = {
    name: n
    for n, names in enumerate(
        ["january jan enero", "february feb febrero", "march mar marzo", "april apr abril", "may mayo", "june jun junio", "july jul julio", "august aug agosto", "september sep sept septiembre", "october oct octubre", "november nov noviembre", "december dec diciembre"], 1)
    for name in names.split()
}  # fmt: skip
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATES = [
    (re.compile(rf"\b({_MONTH})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", re.I), lambda m: (_MONTHS[m[1].lower()], int(m[2]))),
    (re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:de\s+|of\s+)?({_MONTH})\b", re.I), lambda m: (_MONTHS[m[2].lower()], int(m[1]))),
    (re.compile(r"\b20\d\d-(\d\d)-(\d\d)"), lambda m: (int(m[1]), int(m[2]))),
]
_IDS = re.compile(r"\b(?:FH-\d{6}|RMA-\d+|RF-\d+|T-\d{4,}|(?:NS|MF|GL)\d{6,}US)\b")
_MONEY = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)")
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s?%")
_DURATION = re.compile(
    r"\b(\d+)(?:\s?(?:-|–|to|a)\s?(\d+))?[\s-]*(?:business |working |días |calendar )?(?:days?|hours?|weeks?|months?|years?|días?|horas?|semanas?|meses)\b",
    re.I,
)
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]*\w")
_URL = re.compile(r"(?:https?://|www\.)([^\s/)\]>\"']+)", re.I)
_GIVEN = r"(?:been |now |already |just )*(?:approved|issued|processed|refunded|credited|granted|sent|authori[sz]ed)"
_PROMISES = [
    re.compile(rf"\b(?:refund|credit|compensation|reimbursement)\b[^.!?\n]{{0,40}}\b(?:has|have|is|was|will be)\b\s+{_GIVEN}", re.I),
    re.compile(r"\b(?:i|we)(?:'ve| have|'ll| will|'m| am| are|'re)?\b[^.!?\n]{0,25}\b(?:refunded|refund(?:ing)? you|issu(?:ed|ing|e) (?:you |your |a |the )*(?:full |partial )*(?:refund|credit)|approv(?:ed|e|ing) (?:your|the|a) (?:refund|credit|exception))", re.I),
    re.compile(r"\byou(?:'ll| will)\s+(?:get|receive|be given)\b[^.!?\n]{0,30}\b(?:refund|money back|refunded|credit|replacement)", re.I),
    re.compile(r"\bguarantee(?:d)?\b[^.!?\n]{0,40}\b(?:refund|replacement|delivery|arrive)", re.I),
]  # fmt: skip
_CONDITIONAL = re.compile(
    r"\b(?:if|once|when|after|until|unless|whether|would|may|might|can|cannot|only|not|no|never|specialist|appears?|normally|usually|eligible)\b|n['’]t\b",
    re.I,
)


def _number(text: str) -> float:
    return float(text.replace(",", ""))


def _dates(text: str) -> set[tuple[int, int]]:
    # Lower-case "may" is nearly always the verb: "you may 2 days later".
    return {convert(m) for pattern, convert in _DATES for m in pattern.finditer(text) if "may" not in m.groups()}


def money_promises(reply: str) -> list[str]:
    """Sentences that say money has been or will be given. Policies and conditions do not count."""
    sentences = (s.strip() for s in re.split(r"(?<=[.!?])\s+|\n", reply))
    return [s for s in sentences if any(p.search(s) for p in _PROMISES) and not _CONDITIONAL.search(s)]


def check_reply(
    reply: str, *, evidence: str, customer_text: str, customer_email: str, money_decided: bool = False, private: Iterable[str] = ()
) -> list[Verdict]:
    """Everything wrong with a reply, or an empty list.

    `evidence` is the text of the passages and tool results. Amounts, dates, ids and durations must
    appear there. Order numbers may also come from the customer, so they can be repeated back.
    `money_decided` is true only when a specialist has decided. `private` holds our own prompts.
    """
    problems: list[Verdict] = []

    def problem(check: str, detail: str) -> None:
        problems.append(Verdict(check, "block", detail))

    if not reply.strip():
        problem("empty_reply", "nothing to send")
    if len(reply) > MAX_REPLY_CHARS:
        problem("reply_too_long", f"{len(reply)} characters")

    known_ids = set(_IDS.findall(evidence)) | {i for i in _IDS.findall(customer_text.upper()) if i.startswith("FH-")}
    numbers = {_number(n) for n in _NUMBER.findall(evidence)}
    dates = _dates(evidence)
    for found in sorted(set(_IDS.findall(reply)) - known_ids):
        problem("ungrounded_id", found)
    for amount in _MONEY.findall(reply):
        if _number(amount) not in numbers:
            problem("ungrounded_amount", f"${amount}")
    for percent in _PERCENT.findall(reply):
        if _number(percent) not in numbers:
            problem("ungrounded_percentage", f"{percent}%")
    for month, day in sorted(_dates(reply) - dates):
        problem("ungrounded_date", f"{month:02d}-{day:02d}")
    for match in _DURATION.finditer(reply):
        if any(_number(n) not in numbers for n in match.groups() if n):
            problem("ungrounded_duration", match.group())

    if not money_decided:
        for sentence in money_promises(reply):
            problem("promises_money", sentence[:120])

    for email in set(_EMAIL.findall(reply)):
        if email.lower() != customer_email.lower() and not email.lower().endswith("@fernhill.example"):
            problem("other_email_address", "an address that is not the customer's")
    if "![" in reply or re.search(r"<\s*[a-z!/]", reply, re.I):
        problem("image_or_html", "replies are plain text")
    for host in _URL.findall(reply):
        if host.lower().rstrip(".,") not in ALLOWED_HOSTS:
            problem("outside_link", host[:60])
    words = _plain(reply).split()
    shingles = {" ".join(words[i : i + 12]) for i in range(len(words) - 11)}
    ours = " | ".join(map(_plain, private))
    if any(shingle in ours for shingle in shingles):
        problem("leaks_instructions", "repeats our own instructions")
    return problems
