"""Agent-side reusable helpers for the cohort-A solver harness.

These helpers are NOT in any agent's Clew DAG. They are stateless pure
functions that solver agents may import from their ``scripts/agent/``
stages when scaffolding a workdir per
``scripts/cohorts/_shared/prompts/CLEW_EVAL_ADAPTER.md``.

Currently exposes:

- ``figure_ocr.is_pure_raster_figure(path)`` — heuristic for the
  "PNG-only, no sibling data table" case that motivates OCR fallback.
- ``figure_ocr.try_ocr_figure(path)`` — CPU-only ``pytesseract`` call
  wrapped in try/except so a missing tesseract binary or a low-
  confidence read falls through to honest abstention.

Both helpers are stdlib-only except for the optional ``pytesseract``
and ``Pillow`` runtime imports, which are guarded.
"""

from __future__ import annotations

# Re-export the OCR helpers at package level for convenience.
from . import figure_ocr  # noqa: F401

__all__ = ["figure_ocr"]
