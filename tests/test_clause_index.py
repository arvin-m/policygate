from pathlib import Path

import pytest

from conftest import POLICIES
from policygate.policy import Clause, ClauseIndex, load_clauses
from policygate.policy.clauses import tokenize


def test_tokenizing_drops_punctuation_and_single_characters() -> None:
    assert tokenize("Payment periods (30 days) shall not exceed a limit.") == [
        "payment",
        "periods",
        "30",
        "days",
        "shall",
        "not",
        "exceed",
        "limit",
    ]


def test_the_shipped_corpus_loads(clauses: ClauseIndex) -> None:
    assert len(clauses) == 10
    assert clauses.get("fin.payment-terms") is not None


def test_an_unknown_clause_id_returns_nothing(clauses: ClauseIndex) -> None:
    assert clauses.get("fin.does-not-exist") is None


def test_search_finds_the_clause_a_query_describes(clauses: ClauseIndex) -> None:
    match = clauses.search("supplier invoice settlement period working capital")
    assert match is not None
    clause, score = match
    assert clause.id == "fin.payment-terms"
    assert score > 0


def test_search_is_repeatable(clauses: ClauseIndex) -> None:
    query = "processor personal data subject matter duration"
    assert clauses.search(query) == clauses.search(query)


def test_a_query_matching_nothing_returns_nothing(clauses: ClauseIndex) -> None:
    assert clauses.search("xylophone bicycle marmalade") is None


def test_an_empty_query_returns_nothing(clauses: ClauseIndex) -> None:
    assert clauses.search("   ") is None


def test_ties_break_on_clause_id_rather_than_insertion_order() -> None:
    """Otherwise reordering the corpus file would silently change which clause is cited."""
    shared = "identical wording for both clauses"
    forward = ClauseIndex(
        [Clause(id="b.two", title="Two", text=shared), Clause(id="a.one", title="One", text=shared)]
    )
    reversed_order = ClauseIndex(
        [Clause(id="a.one", title="One", text=shared), Clause(id="b.two", title="Two", text=shared)]
    )

    first = forward.search("identical wording")
    second = reversed_order.search("identical wording")
    assert first is not None and second is not None
    assert first[0].id == second[0].id == "a.one"


def test_an_empty_corpus_is_refused() -> None:
    with pytest.raises(ValueError, match="empty"):
        ClauseIndex([])


def test_duplicate_clause_ids_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "clauses.yaml"
    path.write_text(
        "clauses:\n"
        "  - {id: a.one, title: One, text: first}\n"
        "  - {id: a.one, title: One again, text: second}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate clause id"):
        load_clauses(path)


def test_a_file_without_a_clauses_list_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "clauses.yaml"
    path.write_text("rules: []\n", encoding="utf-8")
    with pytest.raises(ValueError, match="clauses"):
        load_clauses(path)


def test_every_clause_cited_by_a_shipped_pack_exists(clauses: ClauseIndex) -> None:
    """A pinned citation that does not resolve would only surface when a rule happens to fire."""
    from policygate.policy import load_pack

    for name in ("standard", "conservative"):
        for rule in load_pack(POLICIES / "packs" / f"{name}.yaml").rules:
            resolved = clauses.get(rule.clause) or clauses.search(rule.clause)
            assert resolved is not None, f"{name}: {rule.id} cites {rule.clause!r}"
