"""Render the plain-text sample sources into the delivery formats the corpus is read from."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import docx
from fpdf import FPDF

from policygate.parsing import parse

PAGE_MARKER = "---PAGE---"

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "samples" / "sources"
CONTRACTS = ROOT / "samples" / "contracts"
CHECKSUMS = ROOT / "samples" / "checksums.json"

# A fixed timestamp keeps regenerated PDFs from differing only by creation date.
FIXED_TIMESTAMP = datetime(2026, 1, 1, tzinfo=UTC)

FORMATS = {
    "01-northwind-logistics": "pdf",
    "02-beacon-analytics": "docx",
    "03-corvus-systems": "pdf",
    "04-meridian-data": "txt",
    "05-halcyon-staffing": "docx",
    "06-vantage-cloud": "pdf",
}


def pages_of(source: str) -> list[str]:
    return [page.strip("\n") for page in source.split(PAGE_MARKER)]


def write_pdf(pages: list[str], target: Path) -> None:
    pdf = FPDF()
    pdf.set_creation_date(FIXED_TIMESTAMP)
    pdf.set_font("Helvetica", size=11)
    for page in pages:
        pdf.add_page()
        pdf.multi_cell(w=0, h=6, text=page, align="L")
    pdf.output(str(target))


def write_docx(pages: list[str], target: Path) -> None:
    document = docx.Document()
    for index, page in enumerate(pages):
        if index:
            document.add_page_break()
        for line in page.split("\n"):
            document.add_paragraph(line)
    document.save(str(target))


def write_txt(pages: list[str], target: Path) -> None:
    target.write_text("\n\n".join(pages), encoding="utf-8")


WRITERS = {"pdf": write_pdf, "docx": write_docx, "txt": write_txt}


def main() -> None:
    CONTRACTS.mkdir(parents=True, exist_ok=True)
    checksums: dict[str, str] = {}

    for stem, fmt in sorted(FORMATS.items()):
        source = (SOURCES / f"{stem}.txt").read_text(encoding="utf-8")
        target = CONTRACTS / f"{stem}.{fmt}"
        WRITERS[fmt](pages_of(source), target)

        # Checksums are over normalized text, not file bytes.
        checksums[target.name] = parse(target).checksum
        print(f"wrote {target.relative_to(ROOT)}")

    CHECKSUMS.write_text(json.dumps(checksums, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {CHECKSUMS.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
