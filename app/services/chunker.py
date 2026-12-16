from typing import List

def chunk_text(text: str, chunk_size: int = 500, chunk_overlap: int = 50) -> List[str]:
    """
    Splits text into chunks of maximum size with a specified overlap.
    A paragraph-aware recursive splitter that falls back to plain
    character splitting for paragraphs longer than chunk_size.
    """
    if not text:
        return []
    if chunk_size < 1:
        raise ValueError("chunk_size must be at least 1")
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be between 0 and chunk_size - 1")

    paragraphs = text.split("\n\n")
    chunks = []
    current_chunk = ""

    def _split_long_paragraph(paragraph: str) -> List[str]:
        """Splits a single oversized paragraph at character level."""
        parts = []
        start = 0
        length = len(paragraph)
        while start < length:
            end = start + chunk_size
            if end >= length:
                parts.append(paragraph[start:])
                break
            parts.append(paragraph[start:end])
            start = end - chunk_overlap
        return parts

    for paragraph in paragraphs:
        paragraph = paragraph.strip()
        if not paragraph:
            continue

        # Paragraph alone exceeds the size limit: flush the pending chunk
        # and split this paragraph at character level instead.
        if len(paragraph) > chunk_size:
            if current_chunk:
                chunks.append(current_chunk.strip())
                current_chunk = ""
            for part in _split_long_paragraph(paragraph):
                chunks.append(part.strip())
            continue

        # If adding paragraph exceeds chunk_size, store current_chunk and start new one with overlap
        separator_size = 2 if current_chunk else 0
        if len(current_chunk) + separator_size + len(paragraph) > chunk_size:
            if current_chunk:
                chunks.append(current_chunk.strip())

            # Keep overlap context from the tail of the current chunk
            available_overlap = max(0, chunk_size - len(paragraph) - 2)
            overlap_size = min(chunk_overlap, available_overlap, len(current_chunk))
            overlap_text = current_chunk[-overlap_size:] if overlap_size else ""

            current_chunk = (
                overlap_text + "\n\n" + paragraph
                if overlap_text
                else paragraph
            )
        else:
            if current_chunk:
                current_chunk += "\n\n" + paragraph
            else:
                current_chunk = paragraph

    if current_chunk:
        chunks.append(current_chunk.strip())

    return chunks
