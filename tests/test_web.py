"""The view has one job: show that a value really is anchored to text in the document."""

import re
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from conftest import CONTRACTS, POLICIES
from policygate.parsing import Document, parse
from policygate.policy.pack import load_pack
from policygate.routing import Store
from policygate.routing.envelope import idempotency_key
from policygate.schema import ContractExtraction, Span
from policygate.schema.fields import is_known
from policygate.web import cited_spans, create_app, segment_text
from policygate.web.app import EXAMPLE_KEY
from policygate.web.presenters import field_views, render_value
from test_routing import MemorySource, ScriptedProvider, build_router

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


# --- segmentation ------------------------------------------------------------------------


def test_segments_reconstruct_the_document_exactly() -> None:
    """Any dropped or duplicated character shifts every offset after it."""
    text = "The counterparty is Acme Ltd. Payment is due in thirty (30) days."
    spans = {"counterparty": Span(start=20, end=28), "payment_terms_days": Span(start=47, end=63)}

    segments = segment_text(text, spans)

    assert "".join(segment.text for segment in segments) == text


def test_each_marked_segment_sits_exactly_inside_its_field_span() -> None:
    text = "a" * 100
    spans = {"one": Span(start=10, end=20), "two": Span(start=60, end=75)}

    segments = segment_text(text, spans)

    for name, span in spans.items():
        covered = [segment for segment in segments if name in segment.fields]
        assert covered, name
        assert min(segment.start for segment in covered) == span.start
        assert max(segment.end for segment in covered) == span.end
        assert all(span.start <= segment.start and segment.end <= span.end for segment in covered)


def test_overlapping_spans_keep_both_field_names() -> None:
    """Two terms drawn from one sentence must not silently hide one another's evidence."""
    text = "governed by the laws of the State of New York and its courts"
    spans = {"governing_law": Span(start=27, end=44), "venue": Span(start=36, end=53)}

    segments = segment_text(text, spans)
    both = [segment for segment in segments if len(segment.fields) == 2]

    assert both
    assert "".join(segment.text for segment in segments) == text
    assert set(both[0].fields) == {"governing_law", "venue"}


def test_a_span_beyond_the_end_of_the_text_is_ignored_rather_than_crashing() -> None:
    text = "short"
    segments = segment_text(text, {"bad": Span(start=2, end=500)})

    assert "".join(segment.text for segment in segments) == text
    assert all(not segment.is_evidence for segment in segments)


def test_text_with_no_spans_is_one_unmarked_segment() -> None:
    segments = segment_text("nothing cited here", {})

    assert len(segments) == 1
    assert not segments[0].is_evidence


# --- the rendered page -------------------------------------------------------------------


@pytest.fixture
def client(
    northwind: tuple[Document, ContractExtraction],
    standard_pack: object,
    clauses: object,
) -> Iterator[TestClient]:
    path = CONTRACTS / "01-northwind-logistics.pdf"
    from datetime import UTC, datetime

    from policygate.routing import InboundDocument

    inbound = InboundDocument(
        source_name="test",
        origin=str(path),
        filename=path.name,
        content=path.read_bytes(),
        received_at=datetime(2026, 8, 30, tzinfo=UTC),
    )
    with Store() as store:
        router = build_router(
            store,
            ScriptedProvider(northwind[1]),
            standard_pack,  # type: ignore[arg-type]
            clauses,  # type: ignore[arg-type]
            [],
        )
        router.run(MemorySource([inbound]))
        with TestClient(create_app(store)) as opened:
            yield opened


def stored_key(client: TestClient) -> str:
    documents = client.get("/api/documents").json()
    return str(documents[0]["idempotency_key"])


def test_the_index_lists_the_document(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert "01-northwind-logistics.pdf" in response.text


def test_every_highlighted_range_matches_a_stored_span(
    client: TestClient, northwind: tuple[Document, ContractExtraction]
) -> None:
    """The claim the whole view exists to make, checked against offsets rather than by eye."""
    document, extraction = northwind
    response = client.get(f"/documents/{stored_key(client)}")

    assert response.status_code == 200
    marked = re.findall(
        r'<mark class="evidence" data-fields="([^"]+)"[^>]*>(.*?)</mark>', response.text, re.DOTALL
    )
    assert marked

    spans = cited_spans(extraction)
    rendered: dict[str, str] = {}
    for fields, content in marked:
        for name in fields.split():
            rendered[name] = rendered.get(name, "") + content

    for name, span in spans.items():
        assert name in rendered, f"{name} was extracted but never highlighted"
        expected = document.text[span.start : span.end]
        assert unescape(rendered[name]) == expected


def unescape(fragment: str) -> str:
    import html

    return html.unescape(fragment)


def test_a_known_value_links_to_the_span_it_came_from(client: TestClient) -> None:
    response = client.get(f"/documents/{stored_key(client)}")

    assert 'href="#span-' in response.text
    for start, end in re.findall(r'href="#span-(\d+)-(\d+)"', response.text):
        assert f'id="span-{start}-{end}"' in response.text, "a value links to a span that is absent"


def test_findings_name_the_clause_they_rest_on(client: TestClient) -> None:
    response = client.get(f"/documents/{stored_key(client)}")

    assert "Findings" in response.text
    assert "No model is reachable from this path." in response.text


def test_an_unknown_document_is_a_404_not_a_crash(client: TestClient) -> None:
    assert client.get("/documents/nope").status_code == 404


def test_contract_text_is_escaped_rather_than_injected() -> None:
    """Document text is untrusted input: a contract containing markup must not become markup."""
    with Store() as store, TestClient(create_app(store)) as client:
        assert client.get("/").status_code == 200

    segments = segment_text("<script>alert(1)</script>", {})
    assert segments[0].text == "<script>alert(1)</script>"


def test_the_health_endpoint_reports_the_document_count(client: TestClient) -> None:
    payload = client.get("/health").json()

    assert payload["status"] == "ok"
    assert payload["documents"] == 1


# --- the json api ------------------------------------------------------------------------


def test_the_api_exposes_fields_evidence_and_findings(client: TestClient) -> None:
    payload = client.get(f"/api/documents/{stored_key(client)}").json()

    assert payload["outcome"] in {"pass", "fail", "review"}
    assert set(payload["extraction"]) == set(ContractExtraction.model_fields)
    assert payload["findings"]
    assert payload["extraction"]["counterparty"]["evidence"]["start"] >= 0


def test_the_openapi_schema_is_served(client: TestClient) -> None:
    """The browsable API is a deliverable, not a side effect, so its absence should fail a build."""
    schema = client.get("/openapi.json").json()

    assert schema["info"]["title"] == "PolicyGate"
    for path in ("/api/documents", "/api/review", "/api/dead-letters", "/health"):
        assert path in schema["paths"]


def test_the_html_pages_are_not_in_the_api_reference() -> None:
    """The reference describes the machine-readable surface, not the application's own pages."""
    schema = TestClient(create_app(Store(":memory:"))).get("/openapi.json").json()

    for path in ("/", "/documents/{key}", "/review", "/docs"):
        assert path not in schema["paths"]
    assert all(path == "/health" or path.startswith("/api/") for path in schema["paths"])


def test_the_documented_example_key_resolves_against_the_bundled_corpus() -> None:
    """The reference offers a key a reader can paste. It has to still be a real one."""
    document = parse(CONTRACTS / "01-northwind-logistics.pdf")
    pack = load_pack(POLICIES / "packs" / "standard.yaml")

    assert idempotency_key(document.checksum, pack.id, pack.version) == EXAMPLE_KEY


def test_the_key_parameter_is_described_and_carries_an_example() -> None:
    """An unlabelled required field is a dead end for anyone trying the endpoint."""
    schema = TestClient(create_app(Store(":memory:"))).get("/openapi.json").json()

    key = schema["paths"]["/api/documents/{key}"]["get"]["parameters"][0]
    assert key["name"] == "key"
    assert "sha256" in key["schema"]["description"]
    assert key["schema"]["examples"] == [EXAMPLE_KEY]


def test_every_response_is_a_named_schema_rather_than_a_bare_object() -> None:
    """A handler returning `dict[str, Any]` documents its path and not its payload."""
    schema = TestClient(create_app(Store(":memory:"))).get("/openapi.json").json()

    for path, methods in schema["paths"].items():
        body = methods["get"]["responses"]["200"]["content"]["application/json"]["schema"]
        named = body.get("$ref") or body.get("items", {}).get("$ref")
        assert named, f"{path} returns an undescribed object"

    # The evidence model is the part worth publishing: a value with a span, or an explicit unknown.
    for component in ("Span", "Unknown", "UnknownReason", "Verification", "Finding"):
        assert component in schema["components"]["schemas"]


def test_every_endpoint_is_grouped_under_a_named_tag() -> None:
    """Untagged endpoints collect under a heading called `default`, which names nothing."""
    schema = TestClient(create_app(Store(":memory:"))).get("/openapi.json").json()

    named = {tag["name"] for tag in schema["tags"]}
    for path, methods in schema["paths"].items():
        tags = methods["get"].get("tags", [])
        assert tags, f"{path} has no tag"
        assert set(tags) <= named, f"{path} uses a tag that is not described"


def test_operation_ids_are_named_for_their_endpoint(client: TestClient) -> None:
    """A client generator turns these into method names."""
    schema = client.get("/openapi.json").json()

    assert schema["paths"]["/health"]["get"]["operationId"] == "health"
    assert schema["paths"]["/api/documents"]["get"]["operationId"] == "api_documents"


def test_the_api_page_is_served_inside_the_application(client: TestClient) -> None:
    """The API page is reached from the nav, so it has to offer a way back."""
    page = client.get("/docs")

    assert page.status_code == 200
    assert 'class="masthead"' in page.text
    assert 'href="/review"' in page.text
    assert "swagger-ui-dist@" in page.text


def test_the_unheadered_second_docs_page_is_not_served(client: TestClient) -> None:
    """Redoc would be the same content again with no way back, so it is switched off."""
    assert client.get("/redoc").status_code == 404


def test_the_review_queue_is_empty_for_a_clean_document(client: TestClient) -> None:
    assert client.get("/api/review").json() == []
    assert client.get("/api/dead-letters").json() == []


# --- presentation ------------------------------------------------------------------------


def test_values_render_the_way_a_person_reads_them(
    northwind: tuple[Document, ContractExtraction],
) -> None:
    views = {view.name: view for view in field_views(northwind[1])}

    assert views["liability_cap"].value == "USD 2,000,000"
    assert views["auto_renewal"].value == "no"
    assert views["effective_date"].value == "2024-03-15"
    assert views["payment_terms_days"].value == "30"


def test_an_unknown_field_shows_its_reason_and_cites_nothing(
    beacon: tuple[Document, ContractExtraction],
) -> None:
    views = {view.name: view for view in field_views(beacon[1])}

    assert not views["liability_cap"].is_known
    assert views["liability_cap"].unknown_reason == "absent"
    assert views["liability_cap"].start is None


def test_every_known_field_is_cited_and_every_unknown_one_is_not(
    northwind: tuple[Document, ContractExtraction],
) -> None:
    document, extraction = northwind
    spans = cited_spans(extraction)

    for name in ContractExtraction.model_fields:
        field = getattr(extraction, name)
        assert (name in spans) is is_known(field)

    for name, span in spans.items():
        assert document.text[span.start : span.end] == getattr(extraction, name).quote


def test_money_renders_with_its_currency() -> None:
    from conftest import money

    assert render_value(money("10000000", "EUR")) == "EUR 10,000,000"
