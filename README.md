# PolicyGate

A contract review pipeline. A language model extracts key terms from each contract, along with the
text that supports them. A deterministic rules engine then checks those terms against a YAML policy
and decides whether the contract passes, fails, or needs a person.

**[Live instance](https://policygate.onrender.com)**: six sample contracts, each value linked to the
text it came from. The instance sleeps when idle, so the first request takes about a minute.

![Each extracted value highlighted in the contract text](docs/screenshot.png)

## Features

- **Rules, not the model, decide:** policy is YAML evaluated by a rules engine. A test fails the
  build if the policy package can import anything beyond the standard library, `pydantic`, and
  `yaml`.
- **Quotes checked against the source:** each value carries character offsets and the quoted text.
  A misplaced quote is relocated; a quote missing from the document discards the value.
- **Typed unknowns:** a field with no value records why: absent, ambiguous, contradictory,
  unverified, malformed, or below the confidence floor.
- **Mandatory unknown handling:** every rule declares what happens when its field could not be
  read. A pack without it fails to load.
- **Three-valued conditions:** an unreadable field makes a condition undecidable, not false.
- **Schema-constrained output:** the model's response shape is enforced by a JSON Schema passed to
  the decoder.
- **Replaceable model:** recorded responses by default, Ollama locally, or the Anthropic API.
- **At-least-once input, effectively-once output:** an idempotency key stops a repeated document
  from being judged or delivered twice.
- **Signed webhooks:** HMAC-SHA256 over a timestamped payload, with retries, backoff, and a
  dead-letter queue.
- **Measured quality:** `make eval` scores extraction against hand-written labels and fails the
  build below set thresholds.

## Architecture

```mermaid
flowchart TB
    src["Sources: directory, IMAP"] --> parse["Parse PDF, DOCX, TXT"]
    parse --> extract["Extract terms (LLM)"]
    extract --> verify["Verify quotes"]
    verify --> rules["Rules engine"]
    packs[("Policy packs")] --> rules
    rules --> store[("SQLite store")]
    store -->|"needs a person"| review["Review queue"]
    store -->|"decided"| hook["Signed webhook"]
    hook -->|"retries exhausted"| store
    store --> web["Web pages and JSON API"]
```

The model is used only in the extraction step. Everything after it is deterministic.

## Getting started

Requires Docker with Compose.

```bash
docker compose up
```

Open <http://127.0.0.1:8000>. The container processes the sample contracts, then serves the results.
The default provider replays recorded model responses, so no API key or network access is needed.

Without Docker, using [uv](https://docs.astral.sh/uv/):

```bash
uv sync
make ingest                                    # process the samples into a local store
uv run uvicorn policygate.web.main:app         # serve the results
```

To call a live model, set `POLICYGATE_MODEL_PROVIDER` to `ollama` or `anthropic` in `.env`.

## How it works

1. **Collect:** a source yields documents from a directory or an IMAP mailbox.
2. **Parse:** PDF, DOCX, and TXT become normalized text with stable character offsets.
3. **Extract:** the model returns eight fields, each with a value, offsets, a quote, and a
   confidence score, or a reason it has no value.
4. **Verify:** each quote is checked against the document.
5. **Evaluate:** the rules engine applies the policy pack and cites a clause for each finding.
6. **Route:** results are stored. Uncertain ones join the review queue; decided ones go to the
   configured destinations.

| Verification outcome | Meaning | Effect |
|---|---|---|
| `exact` | The quote is at the given offsets | Value kept |
| `relocated` | The quote is elsewhere in the document | Offsets corrected and the correction recorded |
| `unverified` | The quote is not in the document | Value discarded; the field becomes unknown |

A document goes to review when extraction was incomplete or a rule was undecidable.

### Policy

```yaml
- id: payment-terms-within-limit
  description: Payment terms must be 60 days or fewer.
  severity: medium
  clause: fin.payment-terms
  when:
    field: payment_terms_days
    op: at_most
    value: 60
  unknown: review        # required: pass, fail, or review
```

`when` states the compliant condition. Money thresholds are set per currency, and a cap in another
currency is undecidable rather than converted. [Policy packs](policies/README.md) lists every field
and operator.

### Web pages and API

| Path | Purpose |
|---|---|
| `/` | Processed documents and their decisions |
| `/documents/{key}` | One document, with each value highlighted in the text |
| `/review` | Documents waiting for a person |
| `/docs` | API reference |
| `/api/documents`, `/api/documents/{key}` | Documents and findings as JSON |
| `/api/review`, `/api/dead-letters` | Review queue and failed deliveries as JSON |
| `/health` | Status and document count |

All views are read-only.

## Results

Generated by `make eval` from responses recorded with `claude-sonnet-5`, over 6 documents and 48
field extractions. The full report is in [`evaluation/results.md`](evaluation/results.md).

| Metric | Value |
|---|---|
| Precision | 100% |
| Recall | 100% |
| Abstention rate | 10% |
| Abstention precision | 100% |
| Span accuracy | 0% |
| Fabrications | 0 |

Span accuracy is the share of kept values whose model-given offsets were already exact. None were:
every value was recovered by relocating its quote. The contracts are synthetic.
[Evaluation](docs/evaluation.md) explains each metric.

## Configuration

Set in `.env`, copied from [`.env.example`](.env.example). Values already in the environment take
precedence.

| Variable | Default | Effect |
|---|---|---|
| `POLICYGATE_MODEL_PROVIDER` | `recorded` | `recorded`, `ollama`, or `anthropic` |
| `POLICYGATE_MODEL` | per provider | Model id. Defaults to `claude-opus-5` for `anthropic`, `llama3.1` for `ollama` |
| `POLICYGATE_FIXTURES` | `fixtures/model` | Directory of recorded responses |
| `POLICYGATE_RECORD` | unset | `1` writes live responses into the fixture directory |
| `POLICYGATE_DATABASE` | `var/policygate.db` | SQLite store |
| `POLICYGATE_INBOX` | `samples/contracts` | Directory the container processes at startup |
| `ANTHROPIC_API_KEY` | unset | Used only by the `anthropic` provider |
| `OLLAMA_HOST` | `http://localhost:11434` | Used only by the `ollama` provider |
| `PORT` | `8000` | Port the container serves on |

`scripts/ingest.py` also takes `--pack`, `--webhook-url`, `--webhook-secret`, and `--replay`, which
retries dead-lettered deliveries.

## Customizing

Sources, destinations, and model providers are small protocols. A provider implements one method:

```python
from policygate.providers.base import ModelRequest, ModelResponse, TokenUsage


class MyProvider:
    @property
    def name(self) -> str:
        return "mine"

    def complete(self, request: ModelRequest) -> ModelResponse:
        raw = self._call(request.prompt, schema=request.json_schema)
        return ModelResponse(
            content=raw.text,
            model=self._model,
            usage=TokenUsage(input_tokens=raw.in_tokens, output_tokens=raw.out_tokens),
        )
```

A new policy is a new file in `policies/packs/`. [Customizing](docs/customizing.md) covers sources,
destinations, providers, policies, and verifying webhook signatures.

## Project layout

```
src/policygate/
  schema/      Field types: a value with evidence, or a typed unknown
  parsing/     PDF, DOCX, and TXT to normalized text with offsets
  providers/   Model interface, plus recorded, Ollama, and Anthropic
  extraction/  Prompt, schema-constrained call, and quote verification
  policy/      Packs, conditions, clause retrieval, and the rules engine
  routing/     Sources, destinations, retries, dead letters, and the store
  evaluation/  Labels, metrics, and thresholds
  web/         HTML pages and JSON API
policies/      Clause library and policy packs
samples/       Sample contracts and the sources they are generated from
fixtures/      Recorded model responses
evaluation/    Labels, thresholds, and the generated report
scripts/       Sample generation, fixture recording, evaluation, and ingestion
tests/         Test suite
docs/          Design, evaluation, and customizing guides
```

## Development

Requires [uv](https://docs.astral.sh/uv/). It installs the pinned Python version.

```bash
uv sync
make check     # lint, typecheck, and tests
make eval      # score extraction and write evaluation/results.md
```

`make lint`, `make fmt`, `make typecheck`, and `make test` run the steps separately. Tests run
offline: a fixture blocks network connections and clears provider credentials.

## Documentation

- [Design](docs/design.md)
- [Evaluation](docs/evaluation.md)
- [Customizing](docs/customizing.md)
- [Policy packs](policies/README.md)
- [Sample contracts](samples/README.md)

## License

[MIT](LICENSE)
