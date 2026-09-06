"""A read-only view over what the pipeline has decided, in HTML and in JSON."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Request
from fastapi import Path as PathParam
from fastapi.responses import HTMLResponse
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from policygate.routing.store import Store
from policygate.web.highlight import cited_spans, segment_text
from policygate.web.presenters import field_views

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE / "templates"
STATIC = HERE / "static"

DESCRIPTION = """
Compliance decisions made by a deterministic rules engine over facts a language model extracted
and the pipeline verified against the source document.

Every extracted value carries the character range it was drawn from, so a decision can be traced
back to the text that supports it.
"""

TAGS = [
    {
        "name": "Service",
        "description": "Liveness, and what this instance is currently holding.",
    },
    {
        "name": "Documents",
        "description": "Processed documents, their extracted fields and their findings.",
    },
    {
        "name": "Queues",
        "description": "Work held back from delivery: for a person, or for a retry.",
    },
]
"""Grouping for the API reference."""

SWAGGER_UI_VERSION = "5.32.15"
"""Pinned exactly rather than to a major range."""


EXAMPLE_KEY = "5d7c6be90174cfc62663fcae7f11ef62b5a187ad2d1f35d9857e5dbf45aee2c4"
"""A key from the bundled corpus, so the reference is usable without a prior call."""

DocumentKey = Annotated[
    str,
    PathParam(
        description=(
            "Idempotency key of a processed document, as listed by `/api/documents`. "
            "It is a sha256 over the document checksum, the policy pack id, and the pack "
            "version, so the same contract judged under a different policy is a different key."
        ),
        examples=[EXAMPLE_KEY],
    ),
]


def operation_id(route: APIRoute) -> str:
    """Name an endpoint by its function alone."""
    return route.name


def create_app(store: Store) -> FastAPI:
    """Build the application around an already-open store."""
    app = FastAPI(
        title="PolicyGate",
        description=DESCRIPTION,
        version="0.1.0",
        openapi_tags=TAGS,
        generate_unique_id_function=operation_id,
        # Replaced with a page carrying this application's own header. Redoc is dropped.
        docs_url=None,
        redoc_url=None,
    )
    templates = Jinja2Templates(directory=str(TEMPLATES))
    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")

    def load_or_404(key: str) -> Any:
        result = store.load_result(key)
        if result is None:
            raise HTTPException(status_code=404, detail=f"no document with key {key}")
        return result

    @app.get("/docs", response_class=HTMLResponse, include_in_schema=False)
    def docs(request: Request) -> Any:
        return templates.TemplateResponse(
            request=request,
            name="docs.html",
            context={"swagger_version": SWAGGER_UI_VERSION},
        )

    @app.get("/health", tags=["Service"])
    def health() -> dict[str, Any]:
        return {"status": "ok", "documents": len(store.documents())}

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def index(request: Request) -> Any:
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "documents": store.documents(),
                "review_count": len(store.review_items()),
                "dead_letters": store.dead_letters(),
            },
        )

    @app.get("/documents/{key}", response_class=HTMLResponse, include_in_schema=False)
    def document_page(request: Request, key: str) -> Any:
        result = load_or_404(key)
        extraction = result.report.extraction

        return templates.TemplateResponse(
            request=request,
            name="document.html",
            context={
                "record": store.document(key),
                "result": result,
                "segments": segment_text(result.document.text, cited_spans(extraction)),
                "fields": field_views(extraction),
                "findings": result.evaluation.findings,
                "verification": result.report.verification,
            },
        )

    @app.get("/review", response_class=HTMLResponse, include_in_schema=False)
    def review_page(request: Request) -> Any:
        return templates.TemplateResponse(
            request=request,
            name="review.html",
            context={"items": store.review_items()},
        )

    @app.get("/api/documents", tags=["Documents"])
    def api_documents() -> list[dict[str, Any]]:
        """Every processed document, newest last."""
        return [
            {
                "idempotency_key": record.idempotency_key,
                "filename": record.filename,
                "source": record.source_name,
                "outcome": record.outcome.value,
                "needs_review": record.needs_review,
                "model": record.model,
                "pack": f"{record.pack_id}@{record.pack_version}",
                "processed_at": record.processed_at,
            }
            for record in store.documents()
        ]

    @app.get("/api/documents/{key}", tags=["Documents"])
    def api_document(key: DocumentKey) -> dict[str, Any]:
        """One document with its extracted fields, evidence spans, and findings."""
        result = load_or_404(key)
        return {
            "idempotency_key": result.idempotency_key,
            "correlation_id": result.correlation_id,
            "filename": result.inbound.filename,
            "document_checksum": result.document.checksum,
            "outcome": result.outcome.value,
            "needs_review": result.needs_review,
            "extraction": result.report.extraction.model_dump(mode="json"),
            "verification": {
                name: outcome.value for name, outcome in result.report.verification.items()
            },
            "findings": [finding.model_dump(mode="json") for finding in result.evaluation.findings],
        }

    @app.get("/api/review", tags=["Queues"])
    def api_review() -> list[dict[str, Any]]:
        """Documents held back from delivery because a person has to look."""
        return [
            {
                "idempotency_key": item.idempotency_key,
                "filename": item.filename,
                "reason": item.reason,
                "queued_at": item.queued_at,
            }
            for item in store.review_items()
        ]

    @app.get("/api/dead-letters", tags=["Queues"])
    def api_dead_letters() -> list[dict[str, Any]]:
        """Deliveries that exhausted their retries or failed permanently."""
        return [
            {
                "idempotency_key": letter.idempotency_key,
                "destination": letter.destination,
                "attempts": letter.attempts,
                "failure": letter.failure,
                "reason": letter.reason,
                "failed_at": letter.failed_at,
            }
            for letter in store.dead_letters()
        ]

    return app
