"""Per-cohort scoring helpers for scripts/calc_score.py.

This package keeps the orchestrator (``scripts/calc_score.py``) under
the project's 512-line ceiling by hosting one focused module per
cohort, plus a small ``_common`` for shared helpers (claims I/O,
console rendering, shared-verify import shim).
"""
