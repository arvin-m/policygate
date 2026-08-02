"""Per-format text extraction. Each reader returns raw page strings; normalization is shared."""

from __future__ import annotations

from pathlib import Path

import docx
import pypdf


def read_pdf(path: Path) -> list[str]:
    reader = pypdf.PdfReader(path)
    return [page.extract_text() or "" for page in reader.pages]


def read_docx(path: Path) -> list[str]:
    document = docx.Document(str(path))

    blocks = [paragraph.text for paragraph in document.paragraphs]

    # Contract terms live in tables as often as in prose, so tables are kept.
    for table in document.tables:
        for row in table.rows:
            blocks.append(" | ".join(cell.text for cell in row.cells))

    # A .docx has no reliable page structure until laid out, so it is treated as one page.
    return ["\n".join(blocks)]


def read_txt(path: Path) -> list[str]:
    return [path.read_text(encoding="utf-8")]
