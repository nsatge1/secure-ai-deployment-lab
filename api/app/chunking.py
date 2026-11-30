"""Split a document into chunks. Pure text logic: no I/O, easy to test."""

import re


def chunk_text(text: str, size: int, overlap: int) -> list[str]:
    """Split `text` into chunks of about `size` characters.

    Paragraphs are kept whole when possible. Each new chunk starts with the last
    `overlap` characters of the previous one, so a sentence cut at a boundary
    appears complete in at least one chunk.
    """
    # A paragraph is a block of text separated by at least one empty line.
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]

    # A paragraph longer than a chunk is cut into fixed-size pieces.
    pieces: list[str] = []
    for paragraph in paragraphs:
        pieces.extend(paragraph[i : i + size] for i in range(0, len(paragraph), size))

    chunks: list[str] = []
    current = ""
    for piece in pieces:
        if current and len(current) + 2 + len(piece) > size:
            # The current chunk is full: save it, start the next one with its tail.
            chunks.append(current)
            tail = current[-overlap:] if overlap else ""
            current = f"{tail}\n\n{piece}" if tail else piece
        else:
            current = f"{current}\n\n{piece}" if current else piece
    if current:
        chunks.append(current)
    return chunks
