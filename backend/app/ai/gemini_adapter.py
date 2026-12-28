"""Gemini adapter. Used only when GEMINI_API_KEY is set. Staff still confirm every draft."""

from __future__ import annotations

import httpx

from app.ai.llm_adapter import LlmAIAdapter


def gemini_adapter(api_key: str, model: str) -> LlmAIAdapter:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    def complete(system: str, user: str) -> str:
        response = httpx.post(
            url,
            headers={"x-goog-api-key": api_key},
            json={
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
            },
            timeout=20.0,
        )
        response.raise_for_status()
        parts = response.json()["candidates"][0]["content"]["parts"]
        return "".join(part.get("text", "") for part in parts)

    return LlmAIAdapter("gemini", complete)
