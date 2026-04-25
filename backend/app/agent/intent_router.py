"""AI-driven skill router.

Replaces regex-based intent detection in :class:`PlannerAgent` with a
short Claude Sonnet call. The router gets one-line summaries of every
available skill plus a few example utterances, and returns a single
skill id. The caller then dispatches that skill's handler exactly as
the regex path used to.

Design notes:
- ``temperature=0`` so the router is deterministic for a given input.
- ``max_tokens`` is small (one skill id) — the router never explains.
- A strict response-shape check; anything unparseable returns ``None``
  so the caller falls back to regex.
- No DB access. The router is a pure function from text → skill id.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from ..config import get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Skill:
    id: str
    summary: str
    examples: tuple[str, ...]


# Order is preserved in the prompt — keep the most user-relevant first.
SKILLS: tuple[Skill, ...] = (
    Skill(
        id="afford_check",
        summary=(
            "Decide whether a hypothetical spend fits the budget. Non-mutating; "
            "the user is asking 'can I' or 'is it ok to' — they have not spent yet."
        ),
        examples=(
            "Can I afford a 60 EUR dinner tonight?",
            "Is it ok to spend 100 on tickets?",
            "Does a 25 euro lunch fit?",
        ),
    ),
    Skill(
        id="move_between_buckets",
        summary=(
            "Transfer allocated funds between two existing buckets. The user "
            "names a source bucket, a destination bucket, and an amount."
        ),
        examples=(
            "Move 30 EUR from food to activities",
            "Shift 20 from shopping to emergency",
            "Transfer 50 euros from transport into food",
        ),
    ),
    Skill(
        id="suggest_redistribution",
        summary=(
            "Propose how to rebalance buckets when one is running low. The user "
            "is asking for advice on redistributing or rebalancing, not a "
            "specific transfer between two named buckets."
        ),
        examples=(
            "I'm running low on food",
            "Rebalance my buckets",
            "How should I redistribute my money?",
            "Suggest a rebalance",
        ),
    ),
    Skill(
        id="none",
        summary=(
            "No intent matches. The user is providing trip facts (destination, "
            "dates, budget, companions, style), asking general questions, "
            "uploading a file, or anything that isn't a specific command."
        ),
        examples=(
            "Going to Lisbon May 2-6 with 600 EUR",
            "Hotel already paid 420 EUR",
            "What's the weather in Barcelona?",
        ),
    ),
)

_VALID_IDS = {s.id for s in SKILLS}


def _build_system_prompt() -> str:
    lines = [
        "You are a routing classifier for a trip-planning assistant.",
        "Pick exactly ONE skill id that best matches the user's message.",
        "",
        "Available skills:",
    ]
    for skill in SKILLS:
        lines.append(f"- {skill.id}: {skill.summary}")
        for ex in skill.examples:
            lines.append(f'    e.g. "{ex}"')
    lines.extend(
        [
            "",
            'Respond with ONLY the skill id (one of: '
            + ", ".join(s.id for s in SKILLS)
            + "). No explanation, no quotes, no punctuation. If unsure, reply 'none'.",
        ]
    )
    return "\n".join(lines)


_MODEL_ID = "claude-sonnet-4-6"
_MAX_TOKENS = 16


def route_intent(user_text: str) -> Optional[str]:
    """Return the skill id chosen by the router, or ``None`` to fall back to regex.

    Returns ``None`` (caller should fall back) when:
        * the user message is empty or whitespace-only
        * no Anthropic API key is configured
        * the API call fails for any reason
        * the model returns text that isn't a valid skill id

    Returns ``"none"`` (a real skill id) when the model decides nothing
    matches — the caller should treat this the same as no regex hit and
    fall through to the default extraction path.
    """
    text = (user_text or "").strip()
    if not text:
        return None

    settings = get_settings()
    if not settings.has_anthropic_credentials():
        return None

    try:
        import anthropic  # local import so tests without the SDK still work
    except ImportError:
        logger.debug("anthropic SDK unavailable; intent_router falling back.")
        return None

    try:
        client = anthropic.Anthropic(api_key=settings.anthropic_api_key_value())
        response = client.messages.create(
            model=_MODEL_ID,
            max_tokens=_MAX_TOKENS,
            temperature=0,
            system=_build_system_prompt(),
            messages=[{"role": "user", "content": text}],
        )
    except Exception as exc:  # anthropic.APIError, network, etc.
        logger.warning("intent_router call failed (%s) — falling back to regex.", exc)
        return None

    raw = "".join(b.text for b in response.content if b.type == "text").strip().lower()
    # The model is asked for just the id; tolerate a stray trailing word
    # by taking the first token.
    candidate = raw.split()[0].strip(".,:;'\"`") if raw else ""
    if candidate in _VALID_IDS:
        logger.debug("[intent_router] %r → %s", text[:60], candidate)
        return candidate

    logger.warning(
        "[intent_router] model returned unrecognised id %r for %r — falling back.",
        raw,
        text[:60],
    )
    return None
