"""Turn a source file into normalized text with stable character offsets."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from policygate.parsing.document import Document, media_type_for
from policygate.parsing.normalize import PAGE_BREAK, checksum, normalize
from policygate.parsing.readers import read_docx, read_pdf, read_txt

_READERS: dict[str, Callable[[Path], list[str]]] = {
    "application/pdf": read_pdf,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": read_docx,
    "text/plain": read_txt,
}


def parse(path: Path) -> Document:
    """Read a file and return its normalized text."""
    media_type = media_type_for(path)
    pages = _READERS[media_type](path)
    return Document(
        source_name=path.name,
        media_type=media_type,
        page_count=len(pages),
        text=normalize(PAGE_BREAK.join(pages)),
    )


__all__ = [
    "PAGE_BREAK",
    "Document",
    "checksum",
    "media_type_for",
    "normalize",
    "parse",
]
