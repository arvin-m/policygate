"""Split document text into segments so every cited span can be marked in place."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from itertools import pairwise

from policygate.schema import ContractExtraction, Span
from policygate.schema.fields import is_known


@dataclass(frozen=True)
class Segment:
    """A run of text covered by the same set of fields."""

    start: int
    end: int
    text: str
    fields: tuple[str, ...]

    @property
    def is_evidence(self) -> bool:
        return bool(self.fields)


def cited_spans(extraction: ContractExtraction) -> dict[str, Span]:
    """The span behind every field that has one. Unknown fields cite nothing by construction."""
    return {
        name: field.evidence
        for name in ContractExtraction.model_fields
        if is_known(field := getattr(extraction, name))
    }


def segment_text(text: str, spans: Mapping[str, Span]) -> list[Segment]:
    """Cut `text` at every span boundary and label each piece with the fields covering it."""
    usable = {name: span for name, span in spans.items() if span.start < span.end <= len(text)}

    boundaries = {0, len(text)}
    for span in usable.values():
        boundaries.update((span.start, span.end))

    ordered = sorted(boundaries)
    segments: list[Segment] = []

    for start, end in pairwise(ordered):
        covering = tuple(
            sorted(name for name, span in usable.items() if span.start <= start and end <= span.end)
        )
        segments.append(Segment(start=start, end=end, text=text[start:end], fields=covering))

    return segments
