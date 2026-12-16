import io
import zipfile

import docx

from app.services.parsers.base import BaseParser

# Cap on total uncompressed size of a DOCX archive. python-docx fully
# decompresses and parses the XML parts in memory, so a highly-compressed
# malicious archive could otherwise expand far beyond the 10MB upload limit.
_MAX_DECOMPRESSED_BYTES = 100 * 1024 * 1024


def _guard_zip_bomb(file_bytes: bytes) -> None:
    """Rejects DOCX archives whose parts would decompress past the safety cap."""
    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as archive:
            total_uncompressed = sum(info.file_size for info in archive.infolist())
    except zipfile.BadZipFile as e:
        raise ValueError("Not a valid DOCX (ZIP) archive.") from e
    if total_uncompressed > _MAX_DECOMPRESSED_BYTES:
        raise ValueError(
            f"DOCX contents decompress to {total_uncompressed} bytes, "
            f"exceeding the {_MAX_DECOMPRESSED_BYTES} byte safety limit."
        )

def _extract_paragraph_text_with_links(para, rels) -> str:
    """
    Extract text from a python-docx Paragraph, formatting embedded
    <w:hyperlink> URLs inline alongside anchor text.
    """
    full_text = []
    for child in para._element:
        tag = child.tag
        if tag.endswith("r"):
            text = "".join(node.text for node in child.iter() if node.tag.endswith("t") and node.text)
            if text:
                full_text.append(text)
        elif tag.endswith("hyperlink"):
            r_id = None
            for key, val in child.attrib.items():
                if key.endswith("id"):
                    r_id = val
                    break
            
            anchor_text = "".join(node.text for node in child.iter() if node.tag.endswith("t") and node.text).strip()
            url = None
            if r_id and r_id in rels:
                rel = rels[r_id]
                url = getattr(rel, "target_ref", None)
            
            if anchor_text and url:
                if url in anchor_text:
                    full_text.append(anchor_text)
                else:
                    full_text.append(f"{anchor_text} ({url})")
            elif anchor_text:
                full_text.append(anchor_text)
            elif url:
                full_text.append(url)

    text_result = "".join(full_text).strip()
    return text_result if text_result else para.text.strip()


class DocxParser(BaseParser):
    """
    Parses body paragraphs, tables, and embedded hyperlink URLs from DOCX documents.
    """
    def extract_text(self, file_bytes: bytes) -> str:
        if not file_bytes:
            return ""

        file_stream = io.BytesIO(file_bytes)
        _guard_zip_bomb(file_bytes)
        doc = docx.Document(file_stream)
        rels = doc.part.rels
        full_text = []

        # Extract text from document paragraphs
        for para in doc.paragraphs:
            text = _extract_paragraph_text_with_links(para, rels)
            if text:
                full_text.append(text)

        # Extract text from embedded tables
        for table in doc.tables:
            for row in table.rows:
                seen_cells = set()
                row_text = []
                for cell in row.cells:
                    if cell not in seen_cells:
                        seen_cells.add(cell)
                        cell_para_texts = [
                            _extract_paragraph_text_with_links(p, rels)
                            for p in cell.paragraphs
                        ]
                        cell_text = " ".join(t for t in cell_para_texts if t).strip()
                        if cell_text:
                            row_text.append(cell_text)
                if row_text:
                    full_text.append(" | ".join(row_text))

        return "\n\n".join(full_text)
