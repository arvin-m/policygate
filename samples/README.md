# Sample corpus

Every document here is **synthetic**. The counterparties, terms, and figures were invented for
testing. Nothing in this directory is real regulatory guidance, a real agreement, or derived from
one, and each file says so in its first line.

## Layout

| Path | What it is |
|---|---|
| `sources/` | Plain-text originals. Edit these. |
| `contracts/` | The corpus the pipeline reads, rendered from `sources/`. Generated. |
| `checksums.json` | Digest of each contract's normalized text. Generated. |

Rebuild `contracts/` and `checksums.json` after editing any source:

```bash
uv run python scripts/build_samples.py
```

Edit the plain-text sources, not the generated contracts.

## What each document covers

| Document | Format | The case it carries |
|---|---|---|
| `01-northwind-logistics` | PDF, 2 pages | Every field present and unambiguous. The baseline. |
| `02-beacon-analytics` | DOCX | No limitation of liability clause at all. |
| `03-corvus-systems` | PDF | Termination date stated twice, with different values. Also states that no data processing terms apply, which is not the same as being silent. |
| `04-meridian-data` | TXT | `03/04/2025`, which is 3 April or 4 March depending on the reader. |
| `05-halcyon-staffing` | DOCX | Automatic renewal, and payment terms well outside a typical policy threshold. |
| `06-vantage-cloud` | PDF, 2 pages | Commercial terms in a table rather than prose, spanning a page break. |

Five of the six contain a case where the correct answer is unclear or missing.

## Checksums

`checksums.json` records the digest of each contract's **normalized text**, not its file bytes.
File bytes change on every rebuild, for example through archive timestamps. The normalized text
changes only when the content does, which is what would move a recorded evidence span.
