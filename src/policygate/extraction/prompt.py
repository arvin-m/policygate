"""The extraction prompt."""

from __future__ import annotations

from policygate.parsing.document import Document

INSTRUCTIONS = """\
You are extracting specific terms from a commercial contract.

For every field, either report a value with the exact text that supports it, or report it as
unknown with a reason. These rules decide which:

- `quote` must be copied character for character from the document. Do not paraphrase it, do not
  tidy its spacing, and do not join text from two places. It is checked against the document, and
  a quote that does not appear there causes the value to be discarded.
- `evidence` gives the character offsets of that quote. Approximate offsets are acceptable; the
  quote is what identifies the text.
- Report `absent` when the document does not state the term at all. Do not infer it from
  commercial convention, and do not carry a value over from a similar clause.
- Report `contradictory` when the document states the term more than once with values that
  disagree. Do not pick one. A schedule that contradicts the body is the case this exists for.
- Report `ambiguous` when the text supports more than one defensible reading. A numeric date such
  as 03/04/2025 is ambiguous unless the document itself establishes the convention: it is 3 April
  under one and 4 March under another, and guessing is worse than declining.
- `confidence` is your own estimate that the value is correct, from 0 to 1. Report it honestly.
  A low value routes the document to a person, which is a better outcome than a confident error.

Values:

- `counterparty` is the external organisation the agreement is with: the supplier, vendor,
  provider, or agency. Where one party buys and the other supplies, report the one that supplies.
- Dates use ISO format, YYYY-MM-DD.
- `payment_terms_days` is the number of days, as an integer.
- `liability_cap` needs both the amount and the currency it is denominated in. Write the amount
  as plain digits with no thousands separators: 10000000, not 10,000,000.
- `auto_renewal` is true only where the agreement renews without a positive act by a party.
- `data_processing_clause` is true where the agreement incorporates written data processing
  terms. A statement that no such terms are required is `false`, not unknown: the document has
  addressed the question.
"""


def build_prompt(document: Document) -> str:
    return (
        f"{INSTRUCTIONS}\n"
        f"--- BEGIN DOCUMENT ({document.source_name}) ---\n"
        f"{document.text}\n"
        f"--- END DOCUMENT ---\n"
    )
