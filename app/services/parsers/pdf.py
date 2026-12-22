from typing import Any, Dict, List
import unicodedata

import pymupdf

from app.services.parsers.base import BaseParser


def _is_near_white(color_int: int) -> bool:
    r = (color_int >> 16) & 0xFF
    g = (color_int >> 8) & 0xFF
    b = color_int & 0xFF
    return r >= 245 and g >= 245 and b >= 245


def _detect_two_columns(text_blocks: list, page_width: float) -> bool:
    """Return True when text blocks form two distinct side-by-side columns."""
    if page_width <= 0 or len(text_blocks) < 4:
        return False
    mid = page_width * 0.5
    left = [b for b in text_blocks if b[0] < mid * 0.88 and b[2] <= mid * 1.08]
    right = [b for b in text_blocks if b[0] >= mid * 0.92]
    if len(left) < 2 or len(right) < 2:
        return False
    left_top, left_bot = min(b[1] for b in left), max(b[3] for b in left)
    right_top, right_bot = min(b[1] for b in right), max(b[3] for b in right)
    overlap = min(left_bot, right_bot) - max(left_top, right_top)
    return overlap > 40.0


def _extract_page_text_ordered(page) -> tuple[str, bool]:
    """Extract NFKC-normalized page text, ordering left column before right if two-column."""
    raw_blocks = page.get_text("blocks") or []
    text_blocks = [
        b for b in raw_blocks
        if len(b) >= 7 and b[6] == 0 and isinstance(b[4], str) and b[4].strip()
    ]
    page_width = float(getattr(page.rect, "width", 0.0) or 0.0)
    is_two_col = _detect_two_columns(text_blocks, page_width)

    if is_two_col:
        mid = page_width * 0.5
        left = sorted((b for b in text_blocks if b[0] < mid * 0.92), key=lambda b: (b[1], b[0]))
        right = sorted((b for b in text_blocks if b[0] >= mid * 0.92), key=lambda b: (b[1], b[0]))
        ordered = left + right
        page_text = "\n".join(b[4].strip() for b in ordered)
    else:
        page_text = (page.get_text("text") or "").strip()

    normalized = unicodedata.normalize("NFKC", page_text).strip()
    return normalized, is_two_col


class PDFParser(BaseParser):
    """
    Parses layout text and embedded hyperlink metadata from PDF documents using PyMuPDF.
    """

    def parse(self, file_bytes: bytes) -> tuple[str, Dict[str, Any]]:
        """Extract text, embedded links, and layout diagnostics in a single PyMuPDF pass."""
        if not file_bytes:
            return "", {}
        if not file_bytes.lstrip().startswith(b"%PDF-"):
            raise ValueError("Invalid PDF file header.")

        full_text: List[str] = []
        multi_column_pages = 0
        low_text_pages = 0
        tiny_text_spans = 0
        white_text_spans = 0
        total_words = 0

        with pymupdf.open(stream=file_bytes, filetype="pdf") as doc:
            page_count = len(doc)
            for page in doc:
                page_text, is_two_col = _extract_page_text_ordered(page)
                if is_two_col:
                    multi_column_pages += 1
                words = len(page_text.split())
                total_words += words
                if words < 20:
                    low_text_pages += 1

                page_dict = page.get_text("dict") or {}
                for block in page_dict.get("blocks", []):
                    for line in block.get("lines", []):
                        for span in line.get("spans", []):
                            text = (span.get("text") or "").strip()
                            if not text:
                                continue
                            size = float(span.get("size", 10.0) or 10.0)
                            if 0 < size < 2.5:
                                tiny_text_spans += 1
                            color = span.get("color")
                            if isinstance(color, int) and _is_near_white(color):
                                white_text_spans += 1

                # Extract embedded links (annotations) from page
                extracted_links = []
                for link in page.get_links():
                    uri = link.get("uri")
                    if uri and uri.strip():
                        uri_str = uri.strip()
                        if uri_str not in page_text:
                            extracted_links.append(uri_str)

                if extracted_links:
                    unique_uris = list(dict.fromkeys(extracted_links))
                    links_block = "Links: " + ", ".join(unique_uris)
                    page_text = f"{page_text}\n{links_block}" if page_text else links_block

                if page_text:
                    full_text.append(page_text)

        layout = {
            "format": "pdf",
            "page_count": page_count,
            "word_count": total_words,
            "multi_column": multi_column_pages > 0,
            "multi_column_pages": multi_column_pages,
            "low_text_pages": low_text_pages,
            "tiny_text_spans": tiny_text_spans,
            "white_text_spans": white_text_spans,
        }
        return "\n\n".join(full_text), layout

    def extract_text(self, file_bytes: bytes) -> str:
        return self.parse(file_bytes)[0]

    def inspect_layout(self, file_bytes: bytes) -> Dict[str, Any]:
        """Inspect PDF geometry, page count, low-text pages, and hidden/tiny spans."""
        return self.parse(file_bytes)[1]
