"""Helpers shared across every script tree under ``scripts/``.

Unlike the ``scripts/_<driver>/`` packages (``_calc_score``, ``_bundle``,
``_build_summary``), which each serve exactly one top-level driver, this
package is consumed by *all* of them: ``scripts/clew_demos/``,
``scripts/scitex_packages/``, ``scripts/cohorts/``, ``scripts/paper/``
and the top-level drivers.

Its single member today is :mod:`_paths`, the SSoT for "where is the
repository root" — read that module's docstring before adding any new
path anchoring anywhere in this repo.
"""
