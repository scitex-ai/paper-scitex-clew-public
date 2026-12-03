"""Incident 4: evidence files referenced by claims.json with no recorded producer.

For every ``output_file`` in ``.scitex/writer/00_shared/claims.json`` the
evidence is accepted when ONE of these holds:

* a claim on it carries a recorded ``session_id`` (clew session);
* a spec in ``scripts/_register_claims/_specs.py`` declares a ``producer``
  script for it (the existing spec tests prove that script exists and names
  the evidence directory);
* ``config/evidence_allowlist.yaml`` lists it with a non-empty reason.

Anything else is reported. Evidence under a held-out path
(``config/heldout_paths.txt``) is ALWAYS reported, first, and is never opened:
only the path string from claims.json is used.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from ._common import REPO, Finding, read_source
from ._heldout import is_heldout

RULE = "evidence_provenance"
CLAIMS = REPO / ".scitex" / "writer" / "00_shared" / "claims.json"
ALLOWLIST = REPO / "config" / "evidence_allowlist.yaml"


def read_allowlist(path: Path = ALLOWLIST) -> dict[str, str]:
    """``<repo-relative path>: <reason>`` lines; an empty reason is invalid."""
    entries = {}
    for raw in read_source(path).splitlines():
        line = raw.split(" #", 1)[0].strip()
        if not line or line.startswith("#"):
            continue
        key, _, reason = line.partition(":")
        reason = reason.strip().strip("\"'")
        if not reason:
            raise ValueError(f"{path}: {key.strip()} has no reason")
        entries[key.strip()] = reason
    return entries


def spec_producers() -> dict[str, str]:
    """Repo-relative evidence path -> declared producer, from the spec table."""
    from scripts._register_claims._core import Ctx
    from scripts._register_claims._specs import EXPERIMENTS

    ctx = Ctx(str(REPO))
    out = {}
    for spec in EXPERIMENTS:
        if spec.producer is None:
            continue
        path = (
            spec.path_of(ctx)
            if spec.path_of
            else os.path.join(ctx.data_dir, spec.name, "summary.json")
        )
        out[os.path.relpath(path, REPO)] = spec.producer
    return out


def evidence_table(claims_path: Path = CLAIMS) -> dict[str, dict]:
    """output_file -> {claims: [...], session: bool} from claims.json."""
    text = read_source(claims_path)
    data = json.loads(text)  # stx-allow: STX-IO006
    claims = data["claims"]
    table: dict[str, dict] = {}
    for cid, claim in claims.items():
        out = claim.get("output_file")
        if not out:
            continue
        row = table.setdefault(out, {"claims": [], "session": False})
        row["claims"].append(cid)
        row["session"] = row["session"] or bool(claim.get("session_id"))
    return table


def check(claims_path: Path = CLAIMS) -> list[Finding]:
    producers = spec_producers()
    allow = read_allowlist()
    heldout, unproduced = [], []
    for out, row in sorted(evidence_table(claims_path).items()):
        n = len(row["claims"])
        if is_heldout(out):
            heldout.append(
                Finding(
                    RULE,
                    out,
                    0,
                    f"HELD-OUT evidence cited by {n} claim(s) "
                    f"({', '.join(row['claims'])}); file not opened",
                )  # fmt: skip
            )
            continue
        if row["session"] or out in producers or out in allow:
            continue
        unproduced.append(
            Finding(
                RULE,
                out,
                0,
                f"no recorded session, no declared producer, not allowlisted "
                f"({n} claim(s): {', '.join(row['claims'])})",
            )  # fmt: skip
        )
    return heldout + unproduced
