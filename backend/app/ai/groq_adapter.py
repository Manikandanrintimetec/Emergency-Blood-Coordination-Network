"""Groq adapter. Used only when GROQ_API_KEY is set. Staff still confirm every draft."""

from __future__ import annotations

import httpx

from app.ai.llm_adapter import Completion, LlmAIAdapter


def chat_completion(url: str, api_key: str, model: str) -> Completion:
    """Completion call for providers that use the OpenAI chat format."""

    def complete(system: str, user: str) -> str:
        response = httpx.post(
            url,
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model,
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
            timeout=20.0,
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]

    return complete


def groq_adapter(api_key: str, model: str) -> LlmAIAdapter:
    return LlmAIAdapter("groq", chat_completion("https://api.groq.com/openai/v1/chat/completions", api_key, model))


def openai_adapter(api_key: str, model: str) -> LlmAIAdapter:
    return LlmAIAdapter("openai", chat_completion("https://api.openai.com/v1/chat/completions", api_key, model))
