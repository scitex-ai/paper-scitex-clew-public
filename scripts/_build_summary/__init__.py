"""Page-renderer helpers for scripts/build_summary_pdf.py.

Keeps the orchestrator (``scripts/build_summary_pdf.py``) under the project
512-line ceiling. Each focused module renders a single section:

  _common.py    -- mpl helpers (box / arrow), small utilities, data loaders
  _setup.py     -- Section 1  setup diagram
  _results.py   -- Section 2  per-cohort table + bar + per-capsule strip
  _failures.py  -- Section 3  cohort-B failure modes (stacked bar + table)
  _provenance.py-- Section 4  DAG examples (bix-17 + capsule-0238624)
  _conditions.py-- Section 5  versions / token policy / repo HEAD
"""
