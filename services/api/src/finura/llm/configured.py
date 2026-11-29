"""The chat model the settings choose (``FINURA_LLM_PROVIDER``)."""

from finura.core.config import LlmProvider, Settings
from finura.llm import gemini, ollama
from finura.llm.provider import ChatModel


def chat_model(settings: Settings) -> ChatModel:
    """Raises ``LlmError`` when the chosen provider is not configured."""
    if settings.llm_provider is LlmProvider.GEMINI:
        return gemini.from_settings(settings)
    return ollama.from_settings(settings)
