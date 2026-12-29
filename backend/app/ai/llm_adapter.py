"""Shared behaviour for hosted language models. Staff still confirm every draft."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from datetime import datetime

from app.ai.base import staff_zone
from app.ai.stub_adapter import StubAIAdapter
from app.core.enums import BloodGroup, Component, Priority

logger = logging.getLogger("ebcn.ai")

# Takes a system prompt and a user prompt and returns the model's JSON text.
Completion = Callable[[str, str], str]

_INTENTS = {"answer", "draft", "out_of_scope", "refuse_clinical", "summary", "insights", "help"}
_LOCAL_INTENTS = {"out_of_scope", "refuse_clinical", "summary", "insights"}

_SYSTEM = """You are the staff assistant for the Emergency Blood Coordination Network.
Reply in plain English to the staff member's message.

You can:
- draft a blood request from their sentence
- explain shortages, hospital search, donors, family tracking, and roles
- say what is not built when they ask what is missing
- turn away a question that is outside this blood network

When a question is outside this network, set intent to out_of_scope. Do not answer the off-topic question. The reply must say it is outside this blood network and that you can draft a request, explain a shortage, explain family tracking, and list what is not built.
When they ask you to approve release, transfusion, or test clearance, set intent to refuse_clinical and refuse.
When they describe a blood need, set intent to draft and include a draft object. Say that nothing is created until they confirm it.
When they ask for the status or shortage of a request, set intent to summary.
When they ask about slow hospitals, groups running short, or expired stock, set intent to insights.
For other in-scope questions, set intent to answer.
Use only facts from this prompt and the live network context. Do not invent features, screens or buttons.
If a verified answer is given for the topic, stay within its facts.

Not built: real production SMS. Demo OTP, compatible-group substitution, doctor-note upload, a lab-technician role, and an emergency-protocol record are available. Staff can issue a family tracking link from a request, and Donation lab can record a failed test.

Return only JSON with keys intent, reply, and draft.
draft is null, or an object with blood_group, component, units_required, priority, needed_by, notes.
blood_group is one of A+, A-, B+, B-, AB+, AB-, O+, O-.
component is RED_CELLS, PLASMA, PLATELETS, or WHOLE_BLOOD.
priority is critical, urgent, or normal.
needed_by is an ISO datetime in the staff member's time zone, with its UTC offset.
"""

_DRAFT_SYSTEM = """Turn the staff member's sentence into a blood request draft.
Return only JSON with keys blood_group, component, units_required, priority, needed_by.
blood_group is one of A+, A-, B+, B-, AB+, AB-, O+, O-.
component is RED_CELLS, PLASMA, PLATELETS, or WHOLE_BLOOD.
units_required is a whole number from 1 to 50.
priority is critical, urgent, or normal.
needed_by is an ISO datetime in the staff member's time zone, with its UTC offset.
"""

_REWORD_SYSTEM = """Reword the given blood network facts in plain English for hospital staff.
Keep every number and name exactly. Add no facts and give no clinical advice.
Return only JSON with the key reply.
"""


def _choice(value: object, allowed: set[str], fallback: str) -> str:
    return value if isinstance(value, str) and value in allowed else fallback


def _units(value: object, fallback: int) -> int:
    try:
        units = int(str(value))
    except ValueError:
        return fallback
    return units if 1 <= units <= 50 else fallback


def _needed_by(value: object, fallback: str, utc_offset_minutes: int | None) -> str:
    zone = staff_zone(utc_offset_minutes)
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return fallback
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=zone)
    if parsed <= datetime.now(zone):
        return fallback
    return parsed.astimezone(zone).isoformat()


def validated_draft(raw: dict, fallback: dict, utc_offset_minutes: int | None = None) -> dict:
    """Keep only known values from a model draft; anything else comes from the local rules."""
    return {
        "blood_group": _choice(raw.get("blood_group"), {g.value for g in BloodGroup}, fallback["blood_group"]),
        "component": _choice(raw.get("component"), {c.value for c in Component}, fallback["component"]),
        "units_required": _units(raw.get("units_required"), fallback["units_required"]),
        "priority": _choice(raw.get("priority"), {p.value for p in Priority}, fallback["priority"]),
        "needed_by": _needed_by(raw.get("needed_by"), fallback["needed_by"], utc_offset_minutes),
        "notes": fallback["notes"],
        "requires_staff_confirm": True,
    }


def _clock(utc_offset_minutes: int | None) -> str:
    now = datetime.now(staff_zone(utc_offset_minutes)).replace(microsecond=0)
    return f"Current staff time: {now.isoformat()} ({now.strftime('%A')})."


class LlmAIAdapter:
    def __init__(self, provider: str, complete: Completion) -> None:
        self.provider = provider
        self._complete = complete
        self._rules = StubAIAdapter()

    def _ask(self, system: str, user: str) -> dict:
        parsed = json.loads(self._complete(system, user))
        if not isinstance(parsed, dict):
            raise ValueError("model reply is not an object")
        return parsed

    def draft_request(self, free_text: str, utc_offset_minutes: int | None = None) -> dict:
        fallback = self._rules.draft_request(free_text, utc_offset_minutes)
        try:
            raw = self._ask(_DRAFT_SYSTEM, f"{_clock(utc_offset_minutes)}\n\nStaff message:\n{free_text}")
            return validated_draft(raw, fallback, utc_offset_minutes)
        except Exception:
            logger.warning("%s draft failed; using the local assistant instead", self.provider, exc_info=True)
            return fallback

    def summarize_shortage(self, request_payload: dict) -> str:
        return self._reword(self._rules.summarize_shortage(request_payload))

    def operational_insights(self, stats: dict) -> str:
        return self._reword(self._rules.operational_insights(stats))

    def _reword(self, facts: str) -> str:
        try:
            reply = str(self._ask(_REWORD_SYSTEM, facts).get("reply") or "").strip()
        except Exception:
            logger.warning("%s summary failed; using the local assistant instead", self.provider, exc_info=True)
            return facts
        if not reply or sorted(re.findall(r"\d+", reply)) != sorted(re.findall(r"\d+", facts)):
            return facts
        return reply

    def interpret(self, message: str, context: str = "", utc_offset_minutes: int | None = None) -> dict:
        local = self._rules.interpret(message, context, utc_offset_minutes)
        if local["intent"] in _LOCAL_INTENTS:
            local["provider"] = "local"
            return local
        if local["intent"] == "answer":
            context = f"{context}\nVerified answer for this topic: {local['reply']}"
        try:
            return self._chat(message, context, utc_offset_minutes)
        except Exception:
            logger.warning("%s call failed; using the local assistant instead", self.provider, exc_info=True)
            local["provider"] = "local"
            return local

    def _chat(self, message: str, context: str, utc_offset_minutes: int | None) -> dict:
        user = f"{_clock(utc_offset_minutes)}\n\nLive network context:\n{context}\n\nStaff message:\n{message}"
        parsed = self._ask(_SYSTEM, user)
        intent = str(parsed.get("intent") or "answer")
        if intent not in _INTENTS:
            intent = "answer"
        if intent in {"summary", "insights"}:
            return {"intent": intent, "reply": "", "provider": self.provider}
        reply = str(parsed.get("reply") or "").strip()
        if not reply:
            raise ValueError("empty reply")
        result = {"intent": intent, "reply": reply, "provider": self.provider}
        draft = parsed.get("draft")
        if intent == "draft":
            fallback = self._rules.draft_request(message, utc_offset_minutes)
            result["draft"] = validated_draft(draft if isinstance(draft, dict) else {}, fallback, utc_offset_minutes)
        return result
