"""The decision path must stay free of any model."""

import ast
import sys
from pathlib import Path

POLICY_PACKAGE = Path(__file__).resolve().parent.parent / "src" / "policygate" / "policy"
SOURCE_ROOT = Path(__file__).resolve().parent.parent / "src"

PERMITTED_THIRD_PARTY = frozenset({"pydantic", "yaml"})
"""Everything the deterministic path is allowed to reach for outside the standard library."""


def imports_of(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.add(node.module)

    return found


def module_path(module: str) -> Path | None:
    candidate = SOURCE_ROOT / Path(*module.split("."))
    if (candidate / "__init__.py").exists():
        return candidate / "__init__.py"
    if candidate.with_suffix(".py").exists():
        return candidate.with_suffix(".py")
    return None


def transitive_imports() -> set[str]:
    """Every module reachable from the policy package, following first-party edges."""
    pending = list(POLICY_PACKAGE.glob("*.py"))
    seen_files: set[Path] = set()
    modules: set[str] = set()

    while pending:
        path = pending.pop()
        if path in seen_files:
            continue
        seen_files.add(path)

        for module in imports_of(path):
            modules.add(module)
            if module.startswith("policygate.") and (target := module_path(module)):
                pending.append(target)

    return modules


def test_the_policy_package_reaches_nothing_that_could_run_a_model() -> None:
    roots = {module.split(".")[0] for module in transitive_imports()}
    third_party = roots - sys.stdlib_module_names - {"policygate"}

    assert third_party <= PERMITTED_THIRD_PARTY, (
        f"the decision path now reaches {sorted(third_party - PERMITTED_THIRD_PARTY)}. "
        "If that dependency is legitimate, it still cannot be reachable from the rules engine."
    )


def test_the_policy_package_does_not_reach_the_provider_layer() -> None:
    """Named explicitly, so the failure message says what went wrong once providers exist."""
    reachable = transitive_imports()
    offenders = sorted(m for m in reachable if "provider" in m or "extract" in m)

    assert not offenders, f"the rules engine must not import {offenders}"


def test_the_guard_would_notice_a_new_dependency() -> None:
    """A test that can only pass is not a test. This proves the whitelist actually bites."""
    roots = {"policygate", "pydantic", "yaml", "anthropic"}
    third_party = roots - sys.stdlib_module_names - {"policygate"}

    assert not third_party <= PERMITTED_THIRD_PARTY
