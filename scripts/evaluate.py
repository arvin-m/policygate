"""Score the sample corpus against ground truth and write the metrics table."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from policygate.config import load_dotenv
from policygate.evaluation import Judgement, Results, evaluate_corpus, render_markdown
from policygate.providers import build_provider

ROOT = Path(__file__).resolve().parent.parent
CONTRACTS = ROOT / "samples" / "contracts"
LABELS = ROOT / "evaluation" / "labels.yaml"
THRESHOLDS = ROOT / "evaluation" / "thresholds.yaml"
REPORT = ROOT / "evaluation" / "results.md"


def check_thresholds(results: Results, path: Path) -> list[str]:
    """Compare measured metrics against the committed floor. Returns failures."""
    if not path.exists():
        return []

    committed = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    overall = results.overall
    failures: list[str] = []

    checks = {
        "precision": overall.precision,
        "recall": overall.recall,
        "abstention_precision": overall.abstention_precision,
        "span_accuracy": overall.span_accuracy,
    }

    for name, floor in (committed.get("minimum") or {}).items():
        measured = checks.get(name)
        if measured is None:
            failures.append(f"{name}: nothing measured, so the floor of {floor} cannot be met")
        elif measured < floor:
            failures.append(f"{name}: {measured:.3f} is below the committed floor of {floor}")

    ceiling = (committed.get("maximum") or {}).get("fabrications")
    if ceiling is not None:
        fabricated = overall.count(Judgement.FABRICATED)
        if fabricated > ceiling:
            failures.append(
                f"fabrications: {fabricated} exceeds the committed ceiling of {ceiling}"
            )

    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contracts", type=Path, default=CONTRACTS)
    parser.add_argument("--labels", type=Path, default=LABELS)
    parser.add_argument("--out", type=Path, default=REPORT)
    parser.add_argument(
        "--no-gate", action="store_true", help="report the numbers without enforcing thresholds"
    )
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    provider = build_provider()

    results, per_document = evaluate_corpus(args.contracts, args.labels, provider)
    rendered = render_markdown(results, per_document, provider.name)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(rendered, encoding="utf-8")
    print(rendered)
    print(f"written to {args.out.relative_to(ROOT)}")

    if args.no_gate:
        return 0

    failures = check_thresholds(results, THRESHOLDS)
    if failures:
        print("\nextraction quality regressed:", file=sys.stderr)
        for failure in failures:
            print(f"  {failure}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
