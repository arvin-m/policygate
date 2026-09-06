"""ASGI entry point."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI

from policygate.config import load_dotenv
from policygate.routing.store import Store
from policygate.web.app import create_app

DATABASE_VAR = "POLICYGATE_DATABASE"
DEFAULT_DATABASE = Path("var/policygate.db")


def build() -> FastAPI:
    load_dotenv(Path(".env"))
    path = Path(os.environ.get(DATABASE_VAR, str(DEFAULT_DATABASE)))
    path.parent.mkdir(parents=True, exist_ok=True)
    return create_app(Store(path))


app = build()
