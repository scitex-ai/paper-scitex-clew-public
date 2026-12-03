"""Per-run materials bundle helpers for scripts/bundle_run.sh.

Each module is kept small (<500 LOC) and focused so the top-level
``bundle_run.sh`` driver can compose them. See ``_bundle.py`` for the
orchestrator entry point invoked by the bash wrapper.
"""
