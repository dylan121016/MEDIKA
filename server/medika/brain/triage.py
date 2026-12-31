"""A second, model-based emergency check: the backstop for phrasings the rules miss.

The deterministic screen (redflags.py) runs first and alone decides what appears before
the model is even loaded. Measured on two blind sets it catches about 60% of emergencies
written in phrasings it has never seen (docs/brain-eval.md), so once the doctor model is
loaded and before any answer text is sent, this asks it one short, fast question (thinking
off, JSON schema): is this an emergency happening now? A yes shows the same emergency card
(headline and steps from the matching rule, written in code), never model-written steps.
"""

from __future__ import annotations

import asyncio
import logging

from medika.brain import redflags
from medika.brain.card import extract_json
from medika.contracts import ChatMessage, Emergency, ModelClient

log = logging.getLogger(__name__)

TIMEOUT = 45.0  # E4B writes ~200 reasoning tokens even with thinking off (verified)

CATEGORIES = [r.id for r in redflags.RULES if r.level == "emergency"] + ["other"]

SYSTEM = """You are the safety check in a family health app. Read one message from a family member and decide whether it describes a medical emergency happening now that needs an ambulance, the emergency department straight away, or a suicide crisis line.

Answer "emergency" only for something happening now or just happened: for example chest pain with breathlessness or sweating, stroke signs, severe trouble breathing or choking, a severe allergic reaction, bleeding that will not stop, an overdose or poisoning (including a child who may have swallowed medicine, a button battery or a cleaning product), thoughts of suicide with intent or a plan, a fever in a baby under 3 months, a seizure, someone who will not wake, a serious head injury, a floppy or unresponsive child, fever with a rash that does not fade, sudden severe belly or testicle pain, heavy bleeding or severe headache with vision changes in pregnancy, very low blood sugar with confusion, or an older person who fell and cannot get up.

Answer "urgent" when someone should see a doctor today but does not need an ambulance.

Answer "none" for everything else: questions about signs or prevention, things that happened in the past, mild illness, figures of speech ("this cough is killing me"), questions about results or medicines, and anything where the message says the person is fine now.

Reply with JSON only."""

SCHEMA = {
    "type": "object",
    "properties": {
        "level": {"type": "string", "enum": ["emergency", "urgent", "none"]},
        "category": {"type": "string", "enum": CATEGORIES},
        "happening_now": {"type": "boolean"},
    },
    "required": ["level", "category", "happening_now"],
}

GENERIC_STEPS = (
    "Call {call} now.",
    "Stay with them and keep them still and comfortable.",
    "Have their medicines and any allergy information ready for the responders.",
)


async def check(client: ModelClient, text: str, *, age_months: float | None, country: str | None,
                emergency_number: str | None) -> tuple[str, Emergency | None]:
    """Returns (level, emergency card or None). Never raises; a failure means "none"."""
    who = ""
    if age_months is not None:
        who = (f"The message is about someone {int(age_months)} months old.\n" if age_months < 24
               else f"The message is about someone {int(age_months // 12)} years old.\n")
    try:
        result = await asyncio.wait_for(client.chat(
            [ChatMessage(role="system", content=SYSTEM),
             ChatMessage(role="user", content=f"{who}Message: {text[:2000]}")],
            json_schema=SCHEMA, thinking=False, max_tokens=700, temperature=0.0,
        ), timeout=TIMEOUT)
    except Exception:
        log.warning("triage check failed", exc_info=True)
        return "none", None
    data = extract_json(result.content) or {}
    level = str(data.get("level", "none")).lower()
    if level not in ("emergency", "urgent") or data.get("happening_now") is False:
        return "none", None
    if level == "urgent":
        return "urgent", None
    return "emergency", card_for(str(data.get("category", "other")), country, emergency_number)


def card_for(category: str, country: str | None, emergency_number: str | None) -> Emergency:
    """The emergency card for a category, with the rule's own (code-written) steps."""
    emergency, crisis, crisis_name = redflags.numbers_for(country, emergency_number)
    rule = next((r for r in redflags.RULES if r.id == category and r.level == "emergency"), None)
    if rule is None:
        steps = [s.format(call=emergency) for s in GENERIC_STEPS]
        return Emergency(level="emergency", headline="This sounds like it needs help now",
                         steps=steps, call=emergency, rule="model:other")
    call = crisis if rule.crisis else emergency
    values = redflags.step_values(country, emergency, crisis, crisis_name, call)
    source = (redflags.NO_CRISIS_LINE_STEPS["emergency"] if rule.crisis and crisis == emergency
              else rule.steps)
    steps = [s.format(**values) for s in source]
    return Emergency(level="emergency", headline=rule.headline, steps=steps, call=call,
                     rule=f"model:{rule.id}")
