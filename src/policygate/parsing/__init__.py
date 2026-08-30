"""Turn a source file into normalized text with stable character offsets."""

from __future__ import annotations

from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import BinaryIO

from policygate.parsing.document import Document, media_type_for
from policygate.parsing.normalize import PAGE_BREAK, checksum, normalize
from policygate.parsing.readers import read_docx, read_pdf, read_txt

_READERS: dict[str, Callable[[BinaryIO], list[str]]] = {
    "application/pdf": read_pdf,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": read_docx,
    "text/plain": read_txt,
}


def parse(path: Path) -> Document:
    """Read a file and return its normalized text."""
    with path.open("rb") as stream:
        return parse_stream(path.name, stream)


def parse_bytes(filename: str, content: bytes) -> Document:
    """Parse a document already held in memory, such as a mail attachment."""
    return parse_stream(filename, BytesIO(content))


def parse_stream(filename: str, stream: BinaryIO) -> Document:
    """Read an open document and return its normalized text."""
    media_type = media_type_for(Path(filename))
    pages = _READERS[media_type](stream)
    return Document(
        source_name=filename,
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
    "parse_bytes",
    "parse_stream",
]
