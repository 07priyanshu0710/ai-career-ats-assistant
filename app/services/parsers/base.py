from abc import ABC, abstractmethod
from typing import Any, Dict


class BaseParser(ABC):
    """
    Abstract base class for all document parsers.
    """

    @abstractmethod
    def extract_text(self, file_bytes: bytes) -> str:
        """
        Accepts document file content as bytes and returns extracted text.
        """
        pass

    def inspect_layout(self, file_bytes: bytes) -> Dict[str, Any]:
        """Return optional deterministic layout and parsability metadata."""
        return {}

    def parse(self, file_bytes: bytes) -> tuple[str, Dict[str, Any]]:
        """Extract text and layout metadata; subclasses may override for single-pass parsing."""
        return self.extract_text(file_bytes), self.inspect_layout(file_bytes)
