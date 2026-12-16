import os
from app.services.parsers.base import BaseParser
from app.services.parsers.pdf import PDFParser
from app.services.parsers.docx import DocxParser

class ParserFactory:
    """
    Factory class to instantiate and return the correct document parser
    based on the file extension.
    """
    @staticmethod
    def get_parser(filename: str) -> BaseParser:
        ext = os.path.splitext(filename)[1].lower()
        if ext == ".pdf":
            return PDFParser()
        elif ext == ".docx":
            return DocxParser()
        else:
            raise ValueError(
                f"Unsupported file format '{ext}'. Only PDF and DOCX files are supported."
            )
