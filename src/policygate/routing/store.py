"""The system of record: what arrived, what was decided, what was delivered, and what failed."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from policygate.extraction.pipeline import ExtractionReport
from policygate.parsing.document import Document
from policygate.policy.finding import Evaluation, Finding, Outcome
from policygate.routing.envelope import InboundDocument, ProcessingResult, now_utc

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    idempotency_key TEXT PRIMARY KEY,
    correlation_id  TEXT NOT NULL,
    source_name     TEXT NOT NULL,
    origin          TEXT NOT NULL,
    filename        TEXT NOT NULL,
    media_type      TEXT NOT NULL,
    checksum        TEXT NOT NULL,
    page_count      INTEGER NOT NULL,
    model           TEXT NOT NULL,
    pack_id         TEXT NOT NULL,
    pack_version    TEXT NOT NULL,
    outcome         TEXT NOT NULL,
    needs_review    INTEGER NOT NULL,
    received_at     TEXT NOT NULL,
    processed_at    TEXT NOT NULL,
    extraction      TEXT NOT NULL,
    report          TEXT NOT NULL,
    text            TEXT NOT NULL,
    content         BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS findings (
    idempotency_key TEXT NOT NULL REFERENCES documents(idempotency_key) ON DELETE CASCADE,
    position        INTEGER NOT NULL,
    rule_id         TEXT NOT NULL,
    severity        TEXT NOT NULL,
    outcome         TEXT NOT NULL,
    reason          TEXT NOT NULL,
    clause_id       TEXT NOT NULL,
    payload         TEXT NOT NULL,
    PRIMARY KEY (idempotency_key, position)
);

-- The uniqueness constraint is the idempotency guarantee itself, not a hint. A second delivery
-- of the same result to the same destination cannot be recorded, so it is not attempted.
CREATE TABLE IF NOT EXISTS deliveries (
    idempotency_key TEXT NOT NULL REFERENCES documents(idempotency_key) ON DELETE CASCADE,
    destination     TEXT NOT NULL,
    attempts        INTEGER NOT NULL,
    delivered_at    TEXT NOT NULL,
    PRIMARY KEY (idempotency_key, destination)
);

CREATE TABLE IF NOT EXISTS review_queue (
    idempotency_key TEXT PRIMARY KEY REFERENCES documents(idempotency_key) ON DELETE CASCADE,
    reason          TEXT NOT NULL,
    queued_at       TEXT NOT NULL,
    resolved_at     TEXT
);

CREATE TABLE IF NOT EXISTS dead_letters (
    idempotency_key TEXT NOT NULL REFERENCES documents(idempotency_key) ON DELETE CASCADE,
    destination     TEXT NOT NULL,
    attempts        INTEGER NOT NULL,
    failure         TEXT NOT NULL,
    reason          TEXT NOT NULL,
    failed_at       TEXT NOT NULL,
    replayed_at     TEXT,
    PRIMARY KEY (idempotency_key, destination)
);

CREATE INDEX IF NOT EXISTS documents_outcome ON documents(outcome);
CREATE INDEX IF NOT EXISTS review_open ON review_queue(resolved_at);
"""


@dataclass(frozen=True)
class StoredDocument:
    """A processed document as the store holds it, without the full extraction payload."""

    idempotency_key: str
    correlation_id: str
    source_name: str
    origin: str
    filename: str
    checksum: str
    model: str
    pack_id: str
    pack_version: str
    outcome: Outcome
    needs_review: bool
    received_at: str
    processed_at: str


@dataclass(frozen=True)
class ReviewItem:
    idempotency_key: str
    filename: str
    reason: str
    queued_at: str


@dataclass(frozen=True)
class DeadLetter:
    """A delivery that exhausted its retries or failed permanently."""

    idempotency_key: str
    destination: str
    attempts: int
    failure: str
    reason: str
    failed_at: str


def _row_to_document(row: sqlite3.Row) -> StoredDocument:
    return StoredDocument(
        idempotency_key=row["idempotency_key"],
        correlation_id=row["correlation_id"],
        source_name=row["source_name"],
        origin=row["origin"],
        filename=row["filename"],
        checksum=row["checksum"],
        model=row["model"],
        pack_id=row["pack_id"],
        pack_version=row["pack_version"],
        outcome=Outcome(row["outcome"]),
        needs_review=bool(row["needs_review"]),
        received_at=row["received_at"],
        processed_at=row["processed_at"],
    )


class Store:
    """SQLite-backed record of everything the router has processed."""

    def __init__(self, path: Path | str = ":memory:") -> None:
        # One shared connection under a lock: an in-memory database is private to its connection.
        self._connection = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._connection.execute("PRAGMA foreign_keys = ON")
            self._connection.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def _query(self, sql: str, parameters: Sequence[Any] = ()) -> list[sqlite3.Row]:
        with self._lock, closing(self._connection.execute(sql, parameters)) as cursor:
            return cursor.fetchall()

    def has(self, key: str) -> bool:
        return bool(self._query("SELECT 1 FROM documents WHERE idempotency_key = ?", (key,)))

    def record(self, result: ProcessingResult, processed_at: datetime | None = None) -> bool:
        """Store a processed document. Returns whether it was new."""
        if self.has(result.idempotency_key):
            return False

        stamp = (processed_at or now_utc()).isoformat()
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO documents (
                    idempotency_key, correlation_id, source_name, origin, filename, media_type,
                    checksum, page_count, model, pack_id, pack_version, outcome, needs_review,
                    received_at, processed_at, extraction, report, text, content
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    result.idempotency_key,
                    result.correlation_id,
                    result.inbound.source_name,
                    result.inbound.origin,
                    result.inbound.filename,
                    result.document.media_type,
                    result.document.checksum,
                    result.document.page_count,
                    result.report.model,
                    result.evaluation.pack_id,
                    result.evaluation.pack_version,
                    result.outcome.value,
                    int(result.needs_review),
                    result.inbound.received_at.isoformat(),
                    stamp,
                    result.report.extraction.model_dump_json(),
                    result.report.model_dump_json(),
                    result.document.text,
                    result.inbound.content,
                ),
            )
            self._connection.executemany(
                """
                INSERT INTO findings (
                    idempotency_key, position, rule_id, severity, outcome, reason, clause_id,
                    payload
                ) VALUES (?,?,?,?,?,?,?,?)
                """,
                [
                    (
                        result.idempotency_key,
                        position,
                        finding.rule_id,
                        finding.severity.value,
                        finding.outcome.value,
                        finding.reason,
                        finding.clause.clause_id,
                        finding.model_dump_json(),
                    )
                    for position, finding in enumerate(result.evaluation.findings)
                ],
            )
        return True

    def was_delivered(self, key: str, destination: str) -> bool:
        return bool(
            self._query(
                "SELECT 1 FROM deliveries WHERE idempotency_key = ? AND destination = ?",
                (key, destination),
            )
        )

    def mark_delivered(self, key: str, destination: str, attempts: int) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT OR IGNORE INTO deliveries (
                    idempotency_key, destination, attempts, delivered_at
                ) VALUES (?,?,?,?)
                """,
                (key, destination, attempts, now_utc().isoformat()),
            )

    def enqueue_review(self, key: str, reason: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT OR IGNORE INTO review_queue (idempotency_key, reason, queued_at)
                VALUES (?,?,?)
                """,
                (key, reason, now_utc().isoformat()),
            )

    def resolve_review(self, key: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "UPDATE review_queue SET resolved_at = ? WHERE idempotency_key = ?",
                (now_utc().isoformat(), key),
            )

    def dead_letter(
        self, key: str, destination: str, attempts: int, failure: str, reason: str
    ) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO dead_letters (
                    idempotency_key, destination, attempts, failure, reason, failed_at
                ) VALUES (?,?,?,?,?,?)
                ON CONFLICT(idempotency_key, destination) DO UPDATE SET
                    attempts = excluded.attempts,
                    failure = excluded.failure,
                    reason = excluded.reason,
                    failed_at = excluded.failed_at,
                    replayed_at = NULL
                """,
                (key, destination, attempts, failure, reason, now_utc().isoformat()),
            )

    def clear_dead_letter(self, key: str, destination: str) -> None:
        """Called when a replay of a dead-lettered delivery finally succeeds."""
        with self._lock, self._connection:
            self._connection.execute(
                "DELETE FROM dead_letters WHERE idempotency_key = ? AND destination = ?",
                (key, destination),
            )

    def documents(self) -> list[StoredDocument]:
        rows = self._query("SELECT * FROM documents ORDER BY processed_at, idempotency_key")
        return [_row_to_document(row) for row in rows]

    def document(self, key: str) -> StoredDocument | None:
        rows = self._query("SELECT * FROM documents WHERE idempotency_key = ?", (key,))
        return _row_to_document(rows[0]) if rows else None

    def findings(self, key: str) -> list[Finding]:
        rows = self._query(
            "SELECT payload FROM findings WHERE idempotency_key = ? ORDER BY position", (key,)
        )
        return [Finding.model_validate_json(row["payload"]) for row in rows]

    def stored_report(self, key: str) -> dict[str, Any] | None:
        rows = self._query("SELECT report FROM documents WHERE idempotency_key = ?", (key,))
        if not rows:
            return None
        payload: dict[str, Any] = json.loads(rows[0]["report"])
        return payload

    def load_result(self, key: str) -> ProcessingResult | None:
        """Rebuild a stored result in full."""
        rows = self._query("SELECT * FROM documents WHERE idempotency_key = ?", (key,))
        if not rows:
            return None

        row = rows[0]
        return ProcessingResult(
            correlation_id=row["correlation_id"],
            idempotency_key=row["idempotency_key"],
            inbound=InboundDocument(
                source_name=row["source_name"],
                origin=row["origin"],
                filename=row["filename"],
                content=row["content"],
                received_at=datetime.fromisoformat(row["received_at"]),
            ),
            document=Document(
                source_name=row["filename"],
                media_type=row["media_type"],
                page_count=row["page_count"],
                text=row["text"],
            ),
            report=ExtractionReport.model_validate_json(row["report"]),
            evaluation=Evaluation(
                pack_id=row["pack_id"],
                pack_version=row["pack_version"],
                document_checksum=row["checksum"],
                findings=tuple(self.findings(key)),
            ),
        )

    def review_items(self, include_resolved: bool = False) -> list[ReviewItem]:
        sql = """
            SELECT r.idempotency_key, r.reason, r.queued_at, d.filename
            FROM review_queue r JOIN documents d USING (idempotency_key)
        """
        if not include_resolved:
            sql += " WHERE r.resolved_at IS NULL"
        sql += " ORDER BY r.queued_at, r.idempotency_key"

        return [
            ReviewItem(
                idempotency_key=row["idempotency_key"],
                filename=row["filename"],
                reason=row["reason"],
                queued_at=row["queued_at"],
            )
            for row in self._query(sql)
        ]

    def dead_letters(self) -> list[DeadLetter]:
        rows = self._query(
            """
            SELECT * FROM dead_letters WHERE replayed_at IS NULL
            ORDER BY failed_at, idempotency_key
            """
        )
        return [
            DeadLetter(
                idempotency_key=row["idempotency_key"],
                destination=row["destination"],
                attempts=row["attempts"],
                failure=row["failure"],
                reason=row["reason"],
                failed_at=row["failed_at"],
            )
            for row in rows
        ]

    def deliveries(self, key: str) -> Iterator[tuple[str, int]]:
        for row in self._query(
            "SELECT destination, attempts FROM deliveries WHERE idempotency_key = ?", (key,)
        ):
            yield row["destination"], row["attempts"]
