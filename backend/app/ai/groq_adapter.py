"""Groq chat adapter. Used only when GROQ_API_KEY is set. Staff still confirm every draft."""

from __future__ import annotations

import json
import logging

import httpx

from app.ai.stub_adapter import StubAIAdapter

logger = logging.getLogger("ebcn.ai")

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
For other in-scope questions, set intent to answer.

Not built: real SMS and OTP, compatible-group substitution, document upload, a lab-technician role, and a separate emergency-release record. Staff can issue a family tracking link from a request, and Donation lab can record a failed test.

Return only JSON with keys intent, reply, and draft.
draft is null, or an object with blood_group, component, units_required, priority, needed_by, notes.
component is RED_CELLS, PLASMA, PLATELETS, or WHOLE_BLOOD.
priority is critical, urgent, or normal.
needed_by is an ISO datetime.
"""


class GroqAdapter:
    def __init__(self, api_key: str, model: str) -> None:
        self.api_key = api_key
        self.model = model
        self._rules = StubAIAdapter()

    def draft_request(self, free_text: str) -> dict:
        return self._rules.draft_request(free_text)

    def summarize_shortage(self, request_payload: dict) -> str:
        return self._rules.summarize_shortage(request_payload)

    def operational_insights(self, stats: dict) -> str:
        return self._rules.operational_insights(stats)

    def interpret(self, message: str, context: str = "") -> dict:
        try:
            return self._complete(message, context)
        except Exception:
            logger.warning("Groq call failed; using the local assistant instead", exc_info=True)
            fallback = self._rules.interpret(message, context)
            fallback["provider"] = "local"
            return fallback

    def _complete(self, message: str, context: str) -> dict:
        user = message if not context else f"Live network context:\n{context}\n\nStaff message:\n{message}"
        response = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": _SYSTEM},
                    {"role": "user", "content": user},
                ],
            },
            timeout=20.0,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        reply = str(parsed.get("reply") or "").strip()
        if not reply:
            raise ValueError("empty reply")
        result = {
            "intent": str(parsed.get("intent") or "answer"),
            "reply": reply,
            "provider": "groq",
        }
        draft = parsed.get("draft")
        if isinstance(draft, dict) and draft.get("blood_group"):
            draft["requires_staff_confirm"] = True
            result["draft"] = draft
            result["intent"] = "draft"
        return result
