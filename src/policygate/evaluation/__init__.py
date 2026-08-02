"""Measuring extraction against hand-checked ground truth."""

from policygate.evaluation.harness import DocumentResult, evaluate_corpus, render_markdown
from policygate.evaluation.labels import DocumentLabel, FieldLabel, LabelError, load_labels
from policygate.evaluation.metrics import Judgement, Results, Tally, judge, values_match

__all__ = [
    "DocumentLabel",
    "DocumentResult",
    "FieldLabel",
    "Judgement",
    "LabelError",
    "Results",
    "Tally",
    "evaluate_corpus",
    "judge",
    "load_labels",
    "render_markdown",
    "values_match",
]
