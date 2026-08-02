# Policy packs

Everything here is **synthetic**. The clauses and thresholds are invented. They are not real
regulatory guidance and are not any organisation's actual policy.

```
policies/
  clauses.yaml        The policy corpus. Findings cite these.
  packs/
    standard.yaml     Baseline commercial policy.
    conservative.yaml Tightened policy for regulated counterparties.
```

Adding a client is adding a file to `packs/`. No Python changes.

## Rule format

```yaml
- id: payment-terms-within-limit
  description: Payment terms must be 60 days or fewer.
  severity: medium              # low | medium | high | critical
  clause: fin.payment-terms     # a clause id, or a query to search the corpus with
  when:                         # the condition that ought to be TRUE
    field: payment_terms_days
    op: at_most
    value: 60
  unknown: review               # required: pass | fail | review
  on_violation: fail            # optional, defaults to fail: fail | review
```

`when` states the **compliant** condition, so a rule reads as the thing that ought to be true
rather than as the breach. Packs are meant to be reviewed by the people who own the policy, and
inverted logic is where review stops being reliable.

## `unknown` is mandatory

Every rule must declare what it does when a value it needs could not be read. A pack that omits
it fails to load, naming the rule:

```
standard.yaml, rule 'payment-terms-within-limit': must declare 'unknown:' as one of pass, fail,
or review. A rule has to say what it does when the value it checks could not be read; there is
no safe default.
```

Each possible default is wrong for some rule: `pass` approves unreadable documents, `fail` mixes
them with real breaches, and `review` sends work to people without the policy owner's agreement.

`review` and `fail` are separate because a breach and an unreadable contract go to different
people.

## Fields and operators

| Field | Kind | Operators |
|---|---|---|
| `counterparty`, `governing_law` | text | `exists`, `equals`, `not_equals`, `one_of`, `contains` |
| `payment_terms_days` | integer | `exists`, `equals`, `not_equals`, `at_most`, `at_least` |
| `effective_date`, `termination_date` | date | `exists`, `equals`, `not_equals`, `before`, `after` |
| `auto_renewal`, `data_processing_clause` | boolean | `exists`, `equals`, `not_equals` |
| `liability_cap` | money | `exists`, `at_most`, `at_least` |

Applying an operator to the wrong kind of field, naming a field that does not exist, or writing
a date as anything but `YYYY-MM-DD` all fail at load with a message naming the rule.

`exists` asks whether a value was found, which is answerable even when the value is not. Use it
to make an absent term a definite violation; use a comparison to let an absent term follow the
rule's `unknown` behaviour instead.

## Money thresholds are per currency

```yaml
when:
  field: liability_cap
  op: at_least
  value:
    USD: 1000000
    EUR: 900000
```

A cap in a currency the threshold does not list cannot be decided, and the rule follows its
`unknown` behaviour. Amounts are not converted between currencies.

## Compound conditions

```yaml
when:
  any_of:
    - field: auto_renewal
      op: equals
      value: false
    - field: termination_date
      op: exists
```

`all_of` and `any_of` nest. Evaluation is three-valued: a branch over an unreadable field is
undecidable rather than false, so a breach is never reported that was not observed. A definitely
false branch still settles an `all_of`, and a definitely true branch still settles an `any_of`,
because in those cases the unreadable field cannot change the answer.

## Citations

A rule's `clause` is either an id in `clauses.yaml`, used as written, or a query, resolved
against the corpus by BM25. Findings record which happened, so a reader can tell an author's
assertion from a scoring function's choice.

Retrieval grounds the **citation**, never the decision. By the time a clause is looked up the
outcome is already fixed, so a poor match degrades an explanation rather than changing a verdict.
