from abc import ABC, abstractmethod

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
