#!/bin/sh
# Ingest first, then serve. The two are separate commands rather than one process because a web
# request that triggered extraction would make page loads cost money and page timeouts lose work.
set -eu

python scripts/ingest.py --database "$POLICYGATE_DATABASE" --inbox "${POLICYGATE_INBOX:-samples/contracts}"

exec uvicorn policygate.web.main:app --host 0.0.0.0 --port "$PORT"
