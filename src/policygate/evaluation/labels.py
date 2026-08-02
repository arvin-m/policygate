"""Loading hand-checked ground truth."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict

from policygate.schema import UnknownReason
from policygate.schema.contract import FIELD_KINDS


class LabelError(ValueError):
    """The label file is malformed. Raised at load, never at comparison time."""


class FieldLabel(BaseModel):
    # Strict: an unquoted comma in a flow mapping silently splits into extra keys.
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: str
    value: Any = None
    reason: UnknownReason | None = None

    @property
    def is_known(self) -> bool:
        return self.status == "known"


class DocumentLabel(BaseModel):
    model_config = ConfigDict(frozen=True)

    note: str = ""
    fields: dict[str, FieldLabel]


def load_labels(path: Path) -> dict[str, DocumentLabel]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or "documents" not in raw:
        raise LabelError(f"{path.name}: expected a top-level 'documents' mapping")

    labels: dict[str, DocumentLabel] = {}
    for name, entry in raw["documents"].items():
        document = DocumentLabel.model_validate(entry)

        # A label file covering only some fields reports precision over a corpus with a hole in it.
        missing = set(FIELD_KINDS) - set(document.fields)
        if missing:
            raise LabelError(f"{path.name}: {name} is missing labels for {sorted(missing)}")

        unexpected = set(document.fields) - set(FIELD_KINDS)
        if unexpected:
            raise LabelError(f"{path.name}: {name} labels unknown fields {sorted(unexpected)}")

        for field_name, label in document.fields.items():
            if label.status not in {"known", "unknown"}:
                raise LabelError(f"{path.name}: {name}.{field_name} has status {label.status!r}")
            if label.is_known and label.value is None:
                raise LabelError(f"{path.name}: {name}.{field_name} is known but has no value")
            if not label.is_known and label.reason is None:
                raise LabelError(f"{path.name}: {name}.{field_name} is unknown but gives no reason")

        labels[name] = document

    return labels
