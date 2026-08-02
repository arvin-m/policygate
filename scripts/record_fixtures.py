"""Record model responses for the sample corpus so the pipeline can run offline."""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

from policygate.config import load_dotenv
from policygate.extraction import extract
from policygate.parsing import parse
from policygate.providers import PROVIDER_VAR, RecordedProvider, build_provider
from policygate.providers.base import ProviderError

ROOT = Path(__file__).resolve().parent.parent
CONTRACTS = ROOT / "samples" / "contracts"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--contracts", type=Path, default=CONTRACTS, help="directory of documents to record"
    )
    parser.add_argument("--only", help="record a single file by name")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    # Names only, so a credential never reaches the terminal or a log.
    loaded = load_dotenv(ROOT / ".env")
    if loaded:
        print(f"loaded from .env: {', '.join(sorted(loaded))}")

    provider = build_provider()
    if isinstance(provider, RecordedProvider):
        print(
            f"{PROVIDER_VAR} selects the recorded provider, which would replay fixtures rather "
            f"than create them. Select a live provider and set POLICYGATE_RECORD=1.",
            file=sys.stderr,
        )
        return 2

    paths = sorted(p for p in args.contracts.iterdir() if p.suffix in {".pdf", ".docx", ".txt"})
    if args.only:
        paths = [p for p in paths if p.name == args.only]
    if not paths:
        print(f"no documents found in {args.contracts}", file=sys.stderr)
        return 2

    failures = 0
    for path in paths:
        document = parse(path)
        started = time.perf_counter()
        try:
            report = extract(document, provider)
        except ProviderError as error:
            failures += 1
            print(f"{path.name}: {error}", file=sys.stderr)
            continue

        elapsed = time.perf_counter() - started
        demoted = ", ".join(report.demoted_fields) or "none"
        print(
            f"{path.name:<32} {elapsed:6.1f}s  "
            f"{report.usage.input_tokens:>6}in {report.usage.output_tokens:>5}out  "
            f"demoted: {demoted}"
        )

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
