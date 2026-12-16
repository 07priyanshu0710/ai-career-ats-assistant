import pymupdf
from app.services.parsers.base import BaseParser

class PDFParser(BaseParser):
    """
    Parses layout text and embedded hyperlink metadata from PDF documents using PyMuPDF.
    """
    def extract_text(self, file_bytes: bytes) -> str:
        if not file_bytes:
            return ""

        # Open PDF from memory bytes with deterministic cleanup
        with pymupdf.open(stream=file_bytes, filetype="pdf") as doc:
            full_text = []

            for page in doc:
                page_text = page.get_text("text").strip()
                
                # Extract embedded links (annotations) from page
                links = page.get_links()
                extracted_links = []
                for link in links:
                    uri = link.get("uri")
                    if uri and uri.strip():
                        uri_str = uri.strip()
                        # Only add if the target URI is not already explicitly in page text
                        if uri_str not in page_text:
                            extracted_links.append(uri_str)

                if extracted_links:
                    unique_uris = list(dict.fromkeys(extracted_links))
                    links_block = "Links: " + ", ".join(unique_uris)
                    page_text = f"{page_text}\n{links_block}" if page_text else links_block

                if page_text:
                    full_text.append(page_text)

            return "\n\n".join(full_text)
