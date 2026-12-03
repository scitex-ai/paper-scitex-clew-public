"""Deterministic enforcement checks for this repository (docs/ENFORCEMENT.md).

Each check returns a list of findings; ``python -m scripts._enforce <check>``
prints them and exits non-zero only when the check's level is ``error``.
Levels live in ``config/enforcement.yaml``; flipping one is a one-line edit.
"""
