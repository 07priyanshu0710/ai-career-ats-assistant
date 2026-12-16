from app.core.ai.base import LLMProvider
from app.core.ai.providers.gemini import GeminiProvider
from app.core.ai.providers.groq import GroqProvider
from app.core.ai.providers.mock import MockProvider
from app.core.ai.providers.openrouter import OpenRouterProvider
from app.core.config import settings

def get_llm_provider(provider_name: str = None) -> LLMProvider:
    """
    Factory function to retrieve the configured LLM provider instance.

    MOCK_AI mode returns the offline MockProvider instead of a live vendor,
    so no call site needs its own MOCK_AI branch.
    """
    if settings.MOCK_AI:
        return MockProvider()
    name = (provider_name or settings.LLM_PROVIDER).lower()
    if name == "gemini":
        return GeminiProvider()
    elif name == "groq":
        return GroqProvider()
    elif name == "openrouter":
        return OpenRouterProvider()
    else:
        raise ValueError(
            f"Unknown LLM provider: {name}. Supported: 'gemini', 'groq', 'openrouter'"
        )
