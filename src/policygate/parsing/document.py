"""The parsed form of a source file."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from policygate.parsing.normalize import checksum
from policygate.schema.fields import Span


class Document(BaseModel):
    """Normalized text plus enough provenance to trace a finding back to a file."""

    model_config = ConfigDict(frozen=True)

    source_name: str
    media_type: str
    page_count: int
    text: str

    @property
    def checksum(self) -> str:
        """Digest of the normalized text."""
        return checksum(self.text)

    def quote(self, span: Span) -> str:
        if not span.is_within(self.text):
            raise ValueError(
                f"span {span.start}:{span.end} exceeds document length {len(self.text)}"
            )
        return span.slice(self.text)

    def contains(self, span: Span, expected: str) -> bool:
        """Whether the span really does quote `expected`."""
        return span.is_within(self.text) and span.slice(self.text) == expected


def media_type_for(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return "application/pdf"
    if suffix == ".docx":
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if suffix == ".txt":
        return "text/plain"
    raise ValueError(f"unsupported document type: {path.suffix or path.name!r}")
