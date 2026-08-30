"""Run the corpus through the full pipeline: source in, decision stored, destinations delivered."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import httpx

from policygate.config import load_dotenv
from policygate.policy import load_clauses, load_pack
from policygate.providers import build_provider
from policygate.routing import DirectorySource, Router, Store, WebhookDestination

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INBOX = ROOT / "samples" / "contracts"
DEFAULT_DATABASE = ROOT / "var" / "policygate.db"
CLAUSES = ROOT / "policies" / "clauses.yaml"
PACKS = ROOT / "policies" / "packs"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inbox", type=Path, default=DEFAULT_INBOX)
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    parser.add_argument("--pack", default="standard")
    parser.add_argument(
        "--webhook-url",
        default=None,
        help="deliver findings here; requires --webhook-secret",
    )
    parser.add_argument("--webhook-secret", default=None)
    parser.add_argument(
        "--replay",
        action="store_true",
        help="re-attempt dead-lettered deliveries instead of reading the inbox",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    loaded = load_dotenv(ROOT / ".env")
    if loaded:
        print(f"loaded from .env: {', '.join(sorted(loaded))}")

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    pack = load_pack(PACKS / f"{args.pack}.yaml")
    clauses = load_clauses(CLAUSES)
    provider = build_provider()

    args.database.parent.mkdir(parents=True, exist_ok=True)

    destinations = []
    client: httpx.Client | None = None
    if args.webhook_url:
        if not args.webhook_secret:
            print("--webhook-url requires --webhook-secret", file=sys.stderr)
            return 2
        client = httpx.Client()
        destinations.append(WebhookDestination(args.webhook_url, args.webhook_secret, client))

    try:
        with Store(args.database) as store:
            router = Router(
                provider=provider,
                pack=pack,
                clauses=clauses,
                store=store,
                destinations=destinations,
            )

            summary = (
                router.replay_dead_letters()
                if args.replay
                else router.run(DirectorySource(args.inbox))
            )

            print(
                f"\nprovider={provider.name} pack={pack.id}@{pack.version} "
                f"processed={summary.processed} duplicates={summary.duplicates} "
                f"review={summary.review} delivered={summary.delivered} "
                f"dead_lettered={summary.dead_lettered} failed={len(summary.failed)}"
            )

            for item in store.review_items():
                print(f"  review: {item.filename} - {item.reason}")
            for letter in store.dead_letters():
                print(f"  dead letter: {letter.destination} - {letter.reason}")

            return 1 if summary.failed else 0
    finally:
        if client is not None:
            client.close()


if __name__ == "__main__":
    raise SystemExit(main())
