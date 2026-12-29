import logging

from app.ai.base import IAIService
from app.ai.gemini_adapter import gemini_adapter
from app.ai.groq_adapter import groq_adapter, openai_adapter
from app.ai.stub_adapter import StubAIAdapter
from app.core.config import Settings, get_settings

logger = logging.getLogger("ebcn.ai")


def build_ai_service(settings: Settings) -> IAIService:
    """The configured provider, or the local assistant when no matching key is set."""
    providers = {
        "gemini": (settings.gemini_api_key, settings.gemini_model, gemini_adapter),
        "groq": (settings.groq_api_key, settings.groq_model, groq_adapter),
        "openai": (settings.openai_api_key, settings.openai_model, openai_adapter),
    }
    choice = settings.ai_provider.strip().lower()
    if choice == "local":
        return StubAIAdapter()
    if choice != "auto" and choice not in providers:
        logger.warning("Unknown AI_PROVIDER %s; using the local assistant", choice)
        return StubAIAdapter()
    for name in providers if choice == "auto" else [choice]:
        api_key, model, build = providers[name]
        if api_key:
            return build(api_key, model)
    if choice != "auto":
        logger.warning("No API key for AI_PROVIDER %s; using the local assistant", choice)
    return StubAIAdapter()


ai_service = build_ai_service(get_settings())
