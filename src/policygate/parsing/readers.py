"""Per-format text extraction. Each reader returns raw page strings; normalization is shared."""

from __future__ import annotations

from typing import BinaryIO

import docx
import pypdf


def read_pdf(stream: BinaryIO) -> list[str]:
    reader = pypdf.PdfReader(stream)
    return [page.extract_text() or "" for page in reader.pages]


def read_docx(stream: BinaryIO) -> list[str]:
    document = docx.Document(stream)

    blocks = [paragraph.text for paragraph in document.paragraphs]

    # Contract terms live in tables as often as in prose, so tables are kept.
    for table in document.tables:
        for row in table.rows:
            blocks.append(" | ".join(cell.text for cell in row.cells))

    # A .docx has no reliable page structure until laid out, so it is treated as one page.
    return ["\n".join(blocks)]


def read_txt(stream: BinaryIO) -> list[str]:
    return [stream.read().decode("utf-8")]
