from policygate.parsing import PAGE_BREAK, checksum, normalize


def test_ligatures_are_folded() -> None:
    # PDF text layers are full of these; a span quoting "ﬁrst" would not match "first".
    assert normalize("the ﬁrst oﬀer") == "the first offer"


def test_exotic_spaces_become_ordinary_ones() -> None:
    # Escapes rather than literal characters, so tidying whitespace cannot defuse the test.
    assert normalize("EUR\u00a0500,000") == "EUR 500,000"
    assert normalize("net\u200930\u2009days") == "net 30 days"


def test_horizontal_whitespace_runs_collapse() -> None:
    assert normalize("net    30\tdays") == "net 30 days"


def test_line_endings_are_unified() -> None:
    assert normalize("one\r\ntwo\rthree") == "one\ntwo\nthree"


def test_indentation_and_trailing_spaces_are_dropped() -> None:
    assert normalize("clause\n    indented   \nnext") == "clause\nindented\nnext"


def test_blank_line_runs_collapse_to_one() -> None:
    assert normalize("a\n\n\n\n\nb") == "a\n\nb"


def test_page_breaks_lose_their_surrounding_whitespace() -> None:
    assert normalize(f"page one \n\n {PAGE_BREAK} \n page two") == f"page one{PAGE_BREAK}page two"


def test_line_break_hyphens_are_preserved() -> None:
    """Rejoining would corrupt genuinely hyphenated terms, and a span must quote real text."""
    assert normalize("third-\nparty processors") == "third-\nparty processors"


def test_normalization_is_idempotent() -> None:
    raw = "  Payment\r\n\r\n\r\n  terms:\tnet 30 \n\n \f\n days  "
    once = normalize(raw)
    assert normalize(once) == once


def test_checksum_tracks_content_not_identity() -> None:
    assert checksum("net 30") == checksum("net 30")
    assert checksum("net 30") != checksum("net 60")
