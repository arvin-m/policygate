# Evaluation

`make eval` extracts all six sample contracts, compares each field with the labels in
`evaluation/labels.yaml`, and writes [`evaluation/results.md`](../evaluation/results.md). It exits
with an error if a metric is outside the limits in `evaluation/thresholds.yaml`. CI runs it on every
push.

## Labels

Each field in each contract is labelled by hand as a known value or as an unknown with a reason.
An unknown label means declining is the right answer, for example a date that reads as either
3 April or 4 March.

## Metrics

| Metric | Calculation | Limit |
|---|---|---|
| Precision | Correct values / values produced | At least 90% |
| Recall | Correct values / values the labels say are present | At least 90% |
| Abstention rate | Fields declined / all fields | Not gated |
| Abstention precision | Declines where the label is unknown / all declines | At least 90% |
| Span accuracy | Values at their given offsets / values kept | Not gated |
| Fabrications | Values produced where the label is unknown | 0 |

Span accuracy is reported but not gated, because relocation recovers misplaced quotes by design.

## Running it

With recorded responses, the default, no key or network access is needed:

```bash
make eval
```

To measure a live model, record new responses first, then evaluate them:

```bash
POLICYGATE_MODEL_PROVIDER=anthropic POLICYGATE_RECORD=1 uv run python scripts/record_fixtures.py
make eval
```

`--only <file name>` records a single contract. The report includes token counts and the cost of
the recorded run.
