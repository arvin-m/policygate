"""A read-only HTML and JSON view over stored decisions."""

from policygate.web.app import create_app
from policygate.web.highlight import Segment, cited_spans, segment_text
from policygate.web.presenters import FieldView, field_views, render_value

__all__ = [
    "FieldView",
    "Segment",
    "cited_spans",
    "create_app",
    "field_views",
    "render_value",
    "segment_text",
]
