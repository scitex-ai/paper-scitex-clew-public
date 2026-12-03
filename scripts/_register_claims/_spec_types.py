"""The two record types of the claim table: ClaimSpec and ExperimentSpec.

Split out of _specs.py (2026-11-25) so that the per-experiment spec modules
(_specs_e1_e2, _specs_e3, _specs_e5, _specs_noharm) can import the types
without importing _specs, which imports them: no import cycle.
"""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class ClaimSpec:
    """One manuscript claim minted from a loaded summary.

    ``source_keys`` (optional) says WHERE in the evidence file each located
    field of the value lives (scitex-writer / scitex-clew locator shape:
    ``{field: {"row": ..., "column": ...}}`` or ``{field: {"pointer": ...}}``).
    With it, ``value`` returns a dict (the located fields plus an optional
    ``template`` for display) and ``clew verify`` re-reads each field from the
    file; without it the claim is a file-hash check plus a value search.
    """

    claim_id: str
    claim_type: str
    value: Callable[[dict], str | dict]
    context: str | Callable[[dict], str]
    source_keys: dict | None = None

    def context_for(self, summary):
        return self.context(summary) if callable(self.context) else self.context


@dataclass(frozen=True)
class ExperimentSpec:
    """A summary.json and the claims minted from it.

    ``path_of`` overrides the default ``data/<name>/summary.json`` lookup for
    the blocks that do not follow it.

    ``producer`` is the repo-relative path of the script that writes the
    evidence file, at its CURRENT location. It is declared here because the
    producers moved from ``scripts/exp_*.py`` to
    ``scripts/{scitex_packages,clew_demos}/`` (commit 4182118, 2026-05-04) and
    nothing in the claim corpus said so: writer's claims.json names only the
    evidence file, and clew's run records still name the old paths. A test
    (tests/scripts/test_register_claims_specs.py) checks that each declared
    producer exists and writes into the evidence file's directory, so the next
    move fails a test instead of silently breaking the chain. ``None`` means
    no producing script exists; the registrar says so instead of guessing.

    ``load`` reads the evidence file into the dict the claim callables see.
    Default is JSON; the cohort-A figure data is a CSV.
    """

    name: str
    claims: tuple[ClaimSpec, ...]
    label: str | None = None
    path_of: Callable | None = None
    producer: str | None = None
    load: Callable[[str], dict] | None = None

    @property
    def test_label(self):
        return self.label or self.name


# EOF
