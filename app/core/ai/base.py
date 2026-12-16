from abc import ABC, abstractmethod
from typing import Any

class LLMProvider(ABC):
    """
    Abstract base class for all LLM provider implementations.
    Ensures the business logic is decoupled from specific vendor dependencies.
    """

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        system_prompt: str = None,
        temperature: float = 0.0,
        response_schema: Any = None,
        **kwargs: Any
    ) -> str:
        """
        Send a completion prompt to the model and return the completed string.
        """
        pass
