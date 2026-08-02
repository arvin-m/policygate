"""A small local index over the policy corpus, used to attach clause text to a finding."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

_TOKEN = re.compile(r"[a-z0-9]+")

_K1 = 1.5
"""Term-frequency saturation. Standard BM25 default."""

_B = 0.75
"""Length normalization. Standard BM25 default."""


def tokenize(text: str) -> list[str]:
    return [token for token in _TOKEN.findall(text.lower()) if len(token) > 1]


class Clause(BaseModel):
    """One provision of the policy corpus."""

    model_config = ConfigDict(frozen=True)

    id: str
    title: str
    text: str

    @property
    def searchable(self) -> str:
        return f"{self.title} {self.text}"


class ClauseIndex:
    """Deterministic BM25 index. Same corpus and same query always give the same clause."""

    def __init__(self, clauses: Iterable[Clause]) -> None:
        self._clauses = {clause.id: clause for clause in clauses}
        if not self._clauses:
            raise ValueError("clause corpus is empty")

        self._terms: dict[str, Counter[str]] = {
            clause_id: Counter(tokenize(clause.searchable))
            for clause_id, clause in self._clauses.items()
        }
        self._lengths = {cid: sum(counts.values()) for cid, counts in self._terms.items()}
        self._average_length = sum(self._lengths.values()) / len(self._lengths)

        self._document_frequency: Counter[str] = Counter()
        for counts in self._terms.values():
            self._document_frequency.update(counts.keys())

    def __len__(self) -> int:
        return len(self._clauses)

    @property
    def clause_ids(self) -> Sequence[str]:
        return sorted(self._clauses)

    def get(self, clause_id: str) -> Clause | None:
        return self._clauses.get(clause_id)

    def _score(self, clause_id: str, query_terms: Sequence[str]) -> float:
        counts = self._terms[clause_id]
        length = self._lengths[clause_id]
        total = len(self._clauses)
        score = 0.0

        for term in query_terms:
            frequency = counts.get(term, 0)
            if not frequency:
                continue
            appearances = self._document_frequency[term]
            idf = math.log(1 + (total - appearances + 0.5) / (appearances + 0.5))
            denominator = frequency + _K1 * (1 - _B + _B * length / self._average_length)
            score += idf * (frequency * (_K1 + 1)) / denominator

        return score

    def search(self, query: str) -> tuple[Clause, float] | None:
        """Best-scoring clause, or None when the query matches nothing at all."""
        query_terms = tokenize(query)
        if not query_terms:
            return None

        # Ties break on clause id, so an edit that equalizes scores cannot change the cited clause.
        ranked = sorted(
            ((self._score(cid, query_terms), cid) for cid in self._clauses),
            key=lambda pair: (-pair[0], pair[1]),
        )
        score, clause_id = ranked[0]
        if score <= 0.0:
            return None
        return self._clauses[clause_id], score


def load_clauses(path: Path) -> ClauseIndex:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or "clauses" not in raw:
        raise ValueError(f"{path.name}: expected a top-level 'clauses' list")

    clauses = [Clause.model_validate(entry) for entry in raw["clauses"]]
    seen: set[str] = set()
    for clause in clauses:
        if clause.id in seen:
            raise ValueError(f"{path.name}: duplicate clause id {clause.id!r}")
        seen.add(clause.id)

    return ClauseIndex(clauses)
