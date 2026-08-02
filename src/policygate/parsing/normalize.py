"""Deterministic text normalization."""

from __future__ import annotations

import hashlib
import re
import unicodedata

PAGE_BREAK = "\f"
"""Separator inserted between pages of a paginated source."""

_HORIZONTAL_WHITESPACE = re.compile(r"[ \t]+")
_SPACE_AROUND_NEWLINE = re.compile(r"[ \t]*\n[ \t]*")
_BLANK_LINE_RUN = re.compile(r"\n{3,}")
_SPACE_AROUND_PAGE_BREAK = re.compile(r"[ \t\n]*\f[ \t\n]*")


def normalize(raw: str) -> str:
    """Fold a raw extracted string into the canonical form spans are measured against."""
    # NFKC folds ligatures and exotic spaces. It changes counts, so it runs before any offset.
    text = unicodedata.normalize("NFKC", raw)

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _HORIZONTAL_WHITESPACE.sub(" ", text)
    text = _SPACE_AROUND_NEWLINE.sub("\n", text)
    text = _BLANK_LINE_RUN.sub("\n\n", text)
    text = _SPACE_AROUND_PAGE_BREAK.sub(PAGE_BREAK, text)
    return text.strip()


def checksum(text: str) -> str:
    """Stable digest of normalized text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
