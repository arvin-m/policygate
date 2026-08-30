"""The README is the only thing most readers will open, so its claims are tested like code."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
SOURCE_DIRS = (ROOT / "src", ROOT / "scripts")
ENTRYPOINT = ROOT / "docker-entrypoint.sh"

# Read from the environment: PORT is supplied by the platform.
SHELL_VARS = frozenset({"PORT", "POLICYGATE_INBOX", "POLICYGATE_DATABASE"})


def variables_read_by_the_code() -> set[str]:
    found: set[str] = set()

    for directory in SOURCE_DIRS:
        for path in directory.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            found.update(re.findall(r'(?:environ|env)\.get\(\s*"([A-Z][A-Z0-9_]*)"', text))
            found.update(re.findall(r'^[A-Z_]*VAR[A-Z_]* = "([A-Z][A-Z0-9_]*)"', text, re.M))

    return found | SHELL_VARS


def variables_documented_in_the_readme() -> set[str]:
    text = README.read_text(encoding="utf-8")
    table = text.split("## Configuration", 1)[1].split("\n## ", 1)[0]

    return set(re.findall(r"^\|\s*`([A-Z][A-Z0-9_]*)`\s*\|", table, re.M))


def test_every_variable_the_code_reads_is_documented() -> None:
    undocumented = variables_read_by_the_code() - variables_documented_in_the_readme()

    assert not undocumented, (
        f"read by the code but absent from the configuration table: {undocumented}"
    )


def test_the_configuration_table_invents_nothing() -> None:
    invented = variables_documented_in_the_readme() - variables_read_by_the_code()

    assert not invented, f"documented but read by nothing: {invented}"


def dockerfile_env() -> set[str]:
    """Names set by `ENV`, including the ones on continuation lines."""
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    joined = text.replace("\\\n", " ")

    names: set[str] = set()
    for line in joined.splitlines():
        if line.startswith("ENV "):
            names.update(re.findall(r"([A-Z][A-Z0-9_]*)=", line))
    return names


def test_the_entrypoint_only_uses_variables_the_container_defines() -> None:
    """A variable the entrypoint expands but nothing sets fails at startup under `set -u`."""
    script = ENTRYPOINT.read_text(encoding="utf-8")
    required = set(re.findall(r"\"\$([A-Z][A-Z0-9_]*)\"", script))
    defaulted = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*):-", script))
    defined = dockerfile_env()

    assert defined, "no ENV names parsed out of the Dockerfile; the parsing is wrong, not the file"
    for name in required - defaulted:
        assert name in defined, f"the entrypoint requires ${name}, which the Dockerfile never sets"


def test_the_readme_reads_as_a_finished_repository() -> None:
    """No roadmap language, no narrator, and nothing pointing at a process a reader cannot see."""
    text = README.read_text(encoding="utf-8").lower()

    for phrase in (
        "todo",
        "fixme",
        "coming soon",
        "for now",
        "work in progress",
        "as we discussed",
        "i decided",
        "the user",
        "tasks/",
        "progress.md",
        "spec.md",
    ):
        assert phrase not in text, f"README contains {phrase!r}"


def test_the_quickstart_command_matches_the_compose_file() -> None:
    """`docker compose up` is the headline promise, so the file it depends on has to exist."""
    assert "docker compose up" in README.read_text(encoding="utf-8")
    assert (ROOT / "docker-compose.yml").exists()
    assert (ROOT / "Dockerfile").exists()


def test_every_make_target_the_readme_names_exists() -> None:
    readme = README.read_text(encoding="utf-8")
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    declared = set(re.findall(r"^([a-z][a-z-]*):", makefile, re.M))

    for target in set(re.findall(r"`make ([a-z-]+)`", readme)):
        assert target in declared, (
            f"README names `make {target}`, which the Makefile does not define"
        )
