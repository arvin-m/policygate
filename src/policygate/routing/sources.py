"""Where documents come from."""

from __future__ import annotations

import email
from collections.abc import Iterator
from email.message import Message
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from policygate.routing.envelope import SUPPORTED_SUFFIXES, InboundDocument, now_utc


@runtime_checkable
class Source(Protocol):
    """Somewhere documents arrive from."""

    @property
    def name(self) -> str: ...

    def poll(self) -> Iterator[InboundDocument]: ...


class DirectorySource:
    """Every supported file in a directory."""

    def __init__(self, directory: Path, name: str = "directory") -> None:
        self._directory = directory
        self._name = name

    @property
    def name(self) -> str:
        return self._name

    def poll(self) -> Iterator[InboundDocument]:
        if not self._directory.is_dir():
            return

        for path in sorted(self._directory.iterdir()):
            if path.suffix.lower() not in SUPPORTED_SUFFIXES or not path.is_file():
                continue

            yield InboundDocument(
                source_name=self._name,
                origin=str(path),
                filename=path.name,
                content=path.read_bytes(),
                received_at=now_utc(),
            )


@runtime_checkable
class ImapConnection(Protocol):
    """The subset of `imaplib.IMAP4` this connector uses."""

    def search(self, charset: str | None, *criteria: str) -> tuple[str, list[Any]]: ...

    def fetch(self, message_set: str, message_parts: str) -> tuple[str, list[Any]]: ...

    def store(self, message_set: str, command: str, flags: str) -> tuple[str, list[Any]]: ...


def attachments_of(message: Message) -> Iterator[tuple[str, bytes]]:
    """Every supported attachment in a message, as (filename, bytes)."""
    for part in message.walk():
        if part.get_content_maintype() == "multipart":
            continue

        filename = part.get_filename()
        if filename is None or Path(filename).suffix.lower() not in SUPPORTED_SUFFIXES:
            continue

        payload = part.get_payload(decode=True)
        if isinstance(payload, bytes) and payload:
            yield filename, payload


class ImapSource:
    """Unread messages in a mailbox, one document per supported attachment."""

    def __init__(
        self,
        connection: ImapConnection,
        name: str = "imap",
        search_criteria: str = "UNSEEN",
        mark_seen: bool = True,
    ) -> None:
        self._connection = connection
        self._name = name
        self._criteria = search_criteria
        self._mark_seen = mark_seen

    @property
    def name(self) -> str:
        return self._name

    def poll(self) -> Iterator[InboundDocument]:
        status, data = self._connection.search(None, self._criteria)
        if status != "OK" or not data or data[0] is None:
            return

        raw_ids = data[0]
        identifiers = raw_ids.split() if isinstance(raw_ids, bytes) else []

        for message_id in identifiers:
            number = message_id.decode("ascii")
            status, payload = self._connection.fetch(number, "(RFC822)")
            if status != "OK":
                continue

            body = next(
                (item[1] for item in payload if isinstance(item, tuple) and len(item) > 1), None
            )
            if not isinstance(body, bytes):
                continue

            message = email.message_from_bytes(body)
            message_ref = message.get("Message-ID", f"uid:{number}")

            for filename, content in attachments_of(message):
                yield InboundDocument(
                    source_name=self._name,
                    origin=f"{message_ref} {filename}",
                    filename=filename,
                    content=content,
                    received_at=now_utc(),
                )

            # Flagged only after handover, so a crash re-delivers rather than drops.
            if self._mark_seen:
                self._connection.store(number, "+FLAGS", "\\Seen")
