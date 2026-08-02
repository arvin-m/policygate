from pathlib import Path

from policygate.config import load_dotenv, parse_env_file


def test_blank_lines_and_comments_are_ignored() -> None:
    assert parse_env_file("\n# a comment\n\nA=1\n") == {"A": "1"}


def test_quotes_are_stripped() -> None:
    assert parse_env_file("A='one'\nB=\"two\"\nC=three") == {"A": "one", "B": "two", "C": "three"}


def test_values_may_contain_the_separator() -> None:
    assert parse_env_file("URL=http://localhost:11434/api") == {"URL": "http://localhost:11434/api"}


def test_an_exported_value_is_not_overridden(tmp_path: Path) -> None:
    """A one-off run would be impossible to reason about if a file could silently win."""
    path = tmp_path / ".env"
    path.write_text("TOKEN=from-file\nOTHER=from-file\n", encoding="utf-8")

    environ = {"TOKEN": "from-shell"}
    loaded = load_dotenv(path, environ)

    assert environ["TOKEN"] == "from-shell"
    assert environ["OTHER"] == "from-file"
    assert loaded == ["OTHER"]


def test_loading_reports_names_but_never_values(tmp_path: Path) -> None:
    """Callers print this. A credential must not be able to reach a log through it."""
    path = tmp_path / ".env"
    path.write_text("ANTHROPIC_API_KEY=super-secret\n", encoding="utf-8")

    loaded = load_dotenv(path, {})
    assert loaded == ["ANTHROPIC_API_KEY"]
    assert "super-secret" not in str(loaded)


def test_a_missing_file_is_not_an_error(tmp_path: Path) -> None:
    assert load_dotenv(tmp_path / "absent.env", {}) == []
