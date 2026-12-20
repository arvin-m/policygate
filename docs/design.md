# Design

## Parsing

Documents become text normalized with NFKC, with page breaks kept as `\f`. Hyphenated line breaks
are not rejoined, because joining them would shift every character offset after the join. Readers
take a binary stream, so a mail attachment is parsed without being written to disk.

## Extraction

The model returns eight fields: counterparty, effective date, termination date, payment terms,
governing law, automatic renewal, liability cap, and whether data processing terms apply. Each
field is either a value with evidence (offsets, a quote, and a confidence score) or an unknown with
a reason.

The response shape is set by a JSON Schema passed to the decoder. The prompt covers meaning only:
which reading counts as correct, and when to decline.

The schema is rewritten into the subset constrained decoders accept:

| Change | Reason |
|---|---|
| `oneOf` becomes `anyOf` | The API rejects `oneOf`. The branches are disjoint on a constant discriminator, so the result is the same. |
| `additionalProperties: false` on every object | Strict decoding requires it |
| Numeric and string constraints removed | Decoders ignore them silently |
| Amounts sent as strings | Pydantic's `Decimal` pattern uses lookahead, which many grammar compilers do not support |

## Unknown values

| Reason | Meaning |
|---|---|
| `absent` | The document does not state it |
| `ambiguous` | The text supports more than one reading |
| `contradictory` | The document states different values in different places |
| `unverified_span` | The quote was not found in the document |
| `malformed` | The value was in a shape the field cannot hold |
| `low_confidence` | The value was below the confidence floor |

Rules can treat these differently. A contract with no liability cap and a contract whose cap
could not be read go to different people.

## Verification

Each value is checked against the parsed text:

1. If the quote is at the given offsets, the value is `exact`.
2. If the quote appears elsewhere, the occurrence nearest the given offset is used, and the value is
   `relocated`.
3. If the quote does not appear, the value is discarded and the field becomes `unverified_span`.

In the sample corpus every kept value was relocated. Without step 2, almost no value would survive.

## Policy evaluation

A pack is a YAML file of rules. Each rule states the condition that must be true, its severity, the
clause it cites, and what happens when its field is unknown: `pass`, `fail`, or `review`. There is
no default for `unknown`; a pack that omits it fails to load.

Conditions are three-valued. A condition on an unknown field is undecidable. `all_of` is false if
any branch is false, and `any_of` is true if any branch is true, even when other branches are
undecidable.

Money thresholds are listed per currency. A cap in an unlisted currency is undecidable, and the rule
follows its `unknown` setting.

The policy package depends only on the standard library, `pydantic`, and `yaml`. A test walks its
import graph and fails if anything else is reachable, so no model client can be imported there.

## Clause citations

A rule's `clause` is either a clause id or a search query. Queries are resolved with BM25 over
`policies/clauses.yaml`. Each finding records which method produced its citation. The citation is
looked up after the outcome is decided, so a poor match affects the explanation, not the decision.

## Routing and delivery

| Concern | Behaviour |
|---|---|
| Duplicates | The idempotency key is the document checksum, pack id, and pack version. A document already judged under the same pack version is skipped. The model is not part of the key, so changing providers does not resend every webhook. |
| Review | A result is held for a person when extraction was incomplete or a rule was undecidable. Held results are not sent to destinations. |
| Retries | Up to four attempts, with exponential backoff and full jitter |
| Transient failures | Network errors, HTTP 5xx, 408, and 429 |
| Permanent failures | Other 4xx responses. Not retried. |
| Dead letters | Failed deliveries are stored and can be retried with `scripts/ingest.py --replay` |

## Webhook signatures

Requests carry an `X-PolicyGate-Signature` header of the form `t=<timestamp>,v1=<hex digest>`. The
digest is HMAC-SHA256 over the timestamp and body together, so the timestamp cannot be changed
without breaking the signature. `verify_signature` checks it in constant time and rejects requests
more than 300 seconds old. Each request also carries correlation and idempotency key headers.

## Recorded responses

The `recorded` provider replays responses from `fixtures/model/`. Each file is keyed by a digest of
the prompt, the JSON Schema, the document checksum, and the token limit. Changing any of them, or a
docstring that Pydantic copies into the schema, requires recording new responses:

```bash
POLICYGATE_MODEL_PROVIDER=anthropic POLICYGATE_RECORD=1 uv run python scripts/record_fixtures.py
```

A test fails if any sample contract has no recorded response for the current request.

## Limits

- The sample contracts are synthetic and few. The results show the pipeline works as designed, not
  how it performs on real agreements.
- Scanned PDFs without a text layer are not supported. An OCR reader registered for
  `application/pdf` would add them without changes downstream.
- The web views are read-only and have no authentication.
- The store is a single SQLite file.
