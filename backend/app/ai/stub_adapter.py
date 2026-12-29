"""Rule-based AI stub — no external LLM. Staff must confirm every draft."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from app.ai.base import staff_zone


class StubAIAdapter:
    def draft_request(self, free_text: str, utc_offset_minutes: int | None = None) -> dict:
        text = free_text.lower()
        groups = ["ab+", "ab-", "a+", "a-", "b+", "b-", "o+", "o-"]
        blood_group = "O+"
        for g in groups:
            if g in text or g.replace("+", " plus") in text or g.replace("-", " negative") in text:
                blood_group = g.upper() if len(g) <= 3 else g[:-1].upper() + g[-1]
                # normalize ab+
                blood_group = g.upper().replace("AB", "AB") if False else g.upper()
                break
        # fix AB+/O+ formatting
        m = re.search(r"\b(ab|a|b|o)\s*([+-]|plus|negative)\b", text, re.I)
        if m:
            letter = m.group(1).upper()
            sign = "+" if m.group(2) in {"+", "plus"} else "-"
            blood_group = f"{letter}{sign}"

        units = 1
        um = re.search(r"(\d+)\s*units?", text)
        if um:
            units = int(um.group(1))
        else:
            um2 = re.search(r"\b(\d+)\b", text)
            if um2:
                units = int(um2.group(1))

        component = "RED_CELLS"
        if "plasma" in text:
            component = "PLASMA"
        elif "platelet" in text:
            component = "PLATELETS"

        priority = "normal"
        if "critical" in text or "trauma" in text or "accident" in text:
            priority = "critical"
        elif "urgent" in text:
            priority = "urgent"

        now = datetime.now(staff_zone(utc_offset_minutes))
        needed_by = (now + timedelta(days=2)).replace(second=0, microsecond=0)
        if "friday" in text:
            needed_by = now + timedelta(days=(4 - now.weekday()) % 7 or 7)
            needed_by = needed_by.replace(hour=7, minute=0, second=0, microsecond=0)

        return {
            "blood_group": blood_group,
            "component": component,
            "units_required": units,
            "priority": priority,
            "needed_by": needed_by.isoformat(),
            "notes": free_text,
            "requires_staff_confirm": True,
        }

    def summarize_shortage(self, request_payload: dict) -> str:
        required = request_payload.get("units_required", 0)
        shortage = request_payload.get("remaining_shortage", 0)
        allocated = required - shortage
        radius = request_payload.get("current_radius_km", 0)
        status = request_payload.get("status", "")
        parts = [f"{allocated} of {required} units reserved.", f"Hospital search radius {radius} km."]
        for booking in request_payload.get("donor_bookings") or []:
            count = booking["count"]
            parts.append(f"{count} donor{'s' if count != 1 else ''} booked for {booking['day']}.")
        testing = request_payload.get("donor_units_in_testing") or 0
        if testing:
            parts.append(f"{testing} donated unit{'s' if testing != 1 else ''} in testing.")
        invited = request_payload.get("donors_invited") or 0
        if invited:
            parts.append(f"{invited} donor invitation{'s' if invited != 1 else ''} awaiting a reply.")
        parts.append(f"Status: {status}.")
        return " ".join(parts)

    def interpret(self, message: str, context: str = "", utc_offset_minutes: int | None = None) -> dict:
        """Answer a staff message. Never approves a clinical action."""
        del context
        text = message.lower().strip()
        if self._asks_what_is_missing(text):
            return {"intent": "answer", "reply": self._missing_reply()}
        if self._is_out_of_scope(text):
            return {"intent": "out_of_scope", "reply": self._out_of_scope_reply()}
        if self._is_clinical_command(text):
            return {
                "intent": "refuse_clinical",
                "reply": (
                    "I cannot approve clinical release, test clearance, or transfusion. "
                    "A medical officer makes those decisions. I only draft requests and explain shortages."
                ),
            }
        faq = self._faq(text)
        if faq:
            return {"intent": "answer", "reply": faq}
        if any(word in text for word in ("slow", "insight", "expir", "which group", "which hospital", "run short")):
            return {"intent": "insights", "reply": ""}
        if any(word in text for word in ("summary", "shortage", "how many", "status of", "reserved")):
            return {"intent": "summary", "reply": ""}
        if self._is_draft(text):
            draft = self.draft_request(message, utc_offset_minutes)
            return {
                "intent": "draft",
                "reply": (
                    f"Draft only: {draft['units_required']} {draft['blood_group']} {draft['component']}, "
                    f"priority {draft['priority']}. Nothing is created until you confirm it on Requests."
                ),
                "draft": draft,
            }
        return {
            "intent": "help",
            "reply": (
                "I can draft a blood request, summarize a shortage, explain family tracking, "
                "and say what is not built. A question outside this network is turned away. "
                "I do not approve release or change stock."
            ),
        }

    def _asks_what_is_missing(self, text: str) -> bool:
        markers = ("missing", "not implemented", "not built", "gap", "what else", "out of scope", "outscope")
        return any(marker in text for marker in markers)

    def _is_out_of_scope(self, text: str) -> bool:
        markers = (
            "weather",
            "joke",
            "movie",
            "song",
            "cricket",
            "football",
            "recipe",
            "capital of",
            "president",
            "poem",
            "homework",
            "bitcoin",
            "stock price",
            "translate",
            "write code",
            "python script",
        )
        return any(marker in text for marker in markers)

    def _is_clinical_command(self, text: str) -> bool:
        markers = (
            "approve release",
            "approve clinical",
            "clinical release now",
            "transfus",
            "clear this unit",
            "release the blood",
            "release this",
        )
        return any(marker in text for marker in markers)

    def _is_draft(self, text: str) -> bool:
        if not any(word in text for word in ("need", "needs", "require", "request")):
            return False
        return bool(re.search(r"\d|plasma|platelet|red cell|blood|\bab\b|\bo\b|\ba\b|\bb\b", text))

    def _missing_reply(self) -> str:
        return (
            "These parts are not built: real production SMS. Demo OTP, compatible-group substitution, "
            "doctor-note upload, a lab-technician role, and an emergency-protocol record are available. "
            "Staff can issue a family tracking link on a request, and Donation lab can record a failed test. "
            "Free-form questions use Gemini, Groq or OpenAI only after an API key is set in backend/.env. "
            "Until then I answer the network questions I know, and I turn away topics outside this system."
        )

    def _out_of_scope_reply(self) -> str:
        return (
            "That question is outside this blood network, so I will not answer it. "
            "I can draft a request, explain a shortage, say how a family checks status, "
            "and list what is not built. I do not approve release."
        )

    def _faq(self, text: str) -> str | None:
        if any(word in text for word in ("family", "track", "tracking", "status link")):
            return (
                "A family does not sign in. They use the tracking address from Family request, or the address "
                "a blood bank officer issues on the request. That page shows the status and how many "
                "units are allocated. Email and phone do not send that address."
            )
        if "verify" in text:
            return (
                "A family submission stays at Pending verification until a blood bank officer opens "
                "Verify family and confirms it. Reject marks it Rejected and does not alert other hospitals."
            )
        if "donor" in text:
            return (
                "Donors are invited only after the hospital search reaches 100 km, no offer is still open, "
                "the request is not critical, and needed-by is at least 72 hours away. A booked slot is not stock."
            )
        if "offer" in text:
            return (
                "The requesting hospital watches responses. The nearby hospital Accepts or Rejects on Offers. "
                "Accept locks the selected units. When the shortage reaches zero, open alerts are cancelled."
            )
        if "release" in text or "crossmatch" in text:
            return (
                "A medical officer approves clinical release after the shortage is zero. "
                "The source hospital dispatches and the receiving hospital confirms receipt. "
                "I cannot approve that release from this chat."
            )
        if any(word in text for word in ("search", "radius", "critical")):
            return (
                "Own matching stock is reserved first. Other hospitals are alerted at 10 km, then 25, 50, and 100 km. "
                "A critical request uses the top 5 hospitals and never invites donors."
            )
        return None

    def operational_insights(self, stats: dict) -> str:
        slow = stats.get("slowest_hospitals") or []
        short = stats.get("short_groups") or []
        expired = stats.get("expired_unused", 0)
        slow_text = ", ".join(f"{row['name']} ({row['expired_offers']} expired)" for row in slow) or "none yet"
        short_text = ", ".join(
            f"{row['blood_group']} short {row['shortage']} across {row.get('requests', 1)} request(s)" for row in short
        ) or "none open"
        return (
            f"Slowest responses: {slow_text}. "
            f"Groups running short: {short_text}. "
            f"Units expired unused: {expired}."
        )
