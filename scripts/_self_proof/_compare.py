"""Pure comparisons for the self-proof receipt (no I/O beyond the given text).

* ``claim_drift``: committed ``config/claims.json`` vs the one a fresh
  ``make paper-evidence`` regenerated -- by claim id, on the stated value.
* ``rendered_values`` / ``rendered_drift``: the values the compile renders
  into ``claims_rendered.tex`` (what the PDF prints), committed vs fresh.
* ``tracked_changes``: tracked files the run changed, split into what the
  pipeline regenerates by design and everything else (drift).
* ``box1``: the outcomes of the Box 1 commands, judged as the manuscript
  states them.
"""

from __future__ import annotations

import re

from scripts._enforce import _build

#: Tracked files a fresh run rewrites by design: the compile outputs of
#: scripts/_enforce/_build.GENERATED (values compared by ``rendered_drift``),
#: plus claims.json, which carries the producing session id (new for every
#: run; values compared by ``claim_drift``), plus the evidence bundle, which
#: ``make paper-evidence`` re-exports as its last step (the committed one is
#: verified by Box 1 before any producer runs; the re-export is verified by
#: ``clew bundle verify`` + ``check-bundle`` inside the target).
REGENERATED = (
    "config/claims.json",
    ".scitex/writer/00_shared/claims.json",
    ".scitex/clew/evidence-bundle.json",
    *_build.GENERATED,
)
REGENERATED_PREFIXES = _build.GENERATED_PREFIXES


def claim_values(claims_doc: dict) -> dict[str, str]:
    """``claim_id -> stated value`` from a claims.json document."""
    claims = claims_doc.get("claims", {})
    if isinstance(claims, list):
        claims = {c["claim_id"]: c for c in claims}
    return {cid: str(c.get("value")) for cid, c in claims.items()}


def claim_drift(committed: dict, regenerated: dict) -> list[dict]:
    """One entry per claim whose value differs, or that exists on one side only."""
    a, b = claim_values(committed), claim_values(regenerated)
    out = []
    for cid in sorted(set(a) | set(b)):
        if cid not in b:
            out.append({"claim_id": cid, "kind": "missing", "committed": a[cid]})
        elif cid not in a:
            out.append({"claim_id": cid, "kind": "added", "regenerated": b[cid]})
        elif a[cid] != b[cid]:
            out.append(
                {
                    "claim_id": cid,
                    "kind": "value",
                    "committed": a[cid],
                    "regenerated": b[cid],
                }
            )
    return out


_RENDERED = re.compile(r"\\@namedef\{v@claim@([^@}]+)@([a-z]+)\}\{(.*)\}\s*$")


def rendered_values(tex: str) -> dict[str, str]:
    """``key@style -> rendered body`` for every ``\\vclaim`` definition."""
    out = {}
    for line in tex.splitlines():
        m = _RENDERED.match(line.strip())
        if m:
            out[f"{m.group(1)}@{m.group(2)}"] = m.group(3)
    return out


def rendered_drift(committed_tex: str, compiled_tex: str) -> list[dict]:
    """Rendered claim definitions that differ between the committed and fresh compile."""
    a, b = rendered_values(committed_tex), rendered_values(compiled_tex)
    out = []
    for key in sorted(set(a) | set(b)):
        if a.get(key) != b.get(key):
            out.append({"key": key, "committed": a.get(key), "compiled": b.get(key)})
    return out


def rendered_claim_count(tex: str) -> int:
    """Distinct claims (not styles) rendered in claims_rendered.tex."""
    return len({key.split("@", 1)[0] for key in rendered_values(tex)})


#: A scitex-session run id (``2026Y-11M-26D-23h46m25s_Osqs``): new for every
#: run, so an output that records its producing run differs only by it.
SESSION_ID = re.compile(r"\d{4}Y-\d{2}M-\d{2}D-\d{2}h\d{2}m\d{2}s_[A-Za-z0-9]{4}")


def session_only_files(diff: str) -> set[str]:
    """Files in a ``git diff`` whose changed lines differ only by session ids."""
    removed: dict[str, list[str]] = {}
    added: dict[str, list[str]] = {}
    current = None
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            current = line.split(" b/", 1)[-1]
            removed.setdefault(current, [])
            added.setdefault(current, [])
        elif current and line.startswith("-") and not line.startswith("---"):
            removed[current].append(SESSION_ID.sub("<run>", line[1:]))
        elif current and line.startswith("+") and not line.startswith("+++"):
            added[current].append(SESSION_ID.sub("<run>", line[1:]))
    return {
        f
        for f in removed
        if (removed[f] or added[f]) and sorted(removed[f]) == sorted(added[f])
    }


def tracked_changes(porcelain: str, diff: str = "") -> dict[str, list[str]]:
    """``git status --porcelain`` lines -> {regenerated, new_run_ids, drift}.

    ``regenerated``: files the pipeline rewrites by design (compared by value
    elsewhere). ``new_run_ids``: outputs whose only change is the id of the
    run that produced them (``diff`` decides). Everything else is drift.
    """
    session_only = session_only_files(diff)
    regen, runs, drift = [], [], []
    for line in porcelain.splitlines():
        if not line.strip():
            continue
        rel = line[3:].split(" -> ")[-1].strip().strip('"')
        if rel in REGENERATED or rel.startswith(REGENERATED_PREFIXES):
            regen.append(rel)
        elif rel in session_only:
            runs.append(rel)
        else:
            drift.append(rel)
    return {
        "regenerated": sorted(regen),
        "new_run_ids": sorted(runs),
        "drift": sorted(drift),
    }


def outcome_of(verify: dict | None, claim_id: str) -> str | None:
    """The clew outcome of one claim in a ``clew verify --json`` result."""
    for c in (verify or {}).get("claims", []):
        if c.get("claim_id") == claim_id:
            return c.get("outcome")
    return None


def box1(
    *,
    claim_id: str,
    slice_rc: int | None,
    slice_text: str,
    compare_rc: int | None,
    compare_text: str,
    tampered: dict | None,
    restored: dict | None,
    bundle_rc: int | None,
    bundle_text: str,
) -> list[dict]:
    """Each Box 1 command with the outcome the manuscript says it prints."""
    rows = [
        {
            "command": f"clew slice {claim_id}",
            # Box 1: the recorded run of summarise_e3_claims.py, its inputs, the
            # kept output e3_claim_states.csv, the dropped output, and the
            # archived inputs under REQUIRED BUT NOT BUNDLED.
            "expected": "level-1 slice: run of summarise_e3_claims.py, kept and dropped outputs, "
            "REQUIRED BUT NOT BUNDLED",
            "ok": slice_rc == 0
            and all(
                s in slice_text
                for s in (
                    "slice level=1",
                    "summarise_e3_claims",
                    "e3_claim_states.csv",
                    "dropped outputs",
                    "REQUIRED BUT NOT BUNDLED",
                )
            ),
        },
        {
            "command": f"clew slice {claim_id} --compare",
            "expected": "runs, files, nodes and edges at levels 0, 1 and 2",
            "ok": compare_rc == 0
            and all(
                re.search(
                    rf"level {n}: runs=\d+ files=\d+ nodes=\d+ edges=\d+", compare_text
                )
                for n in (0, 1, 2)
            ),
        },
        {
            "command": "tamper one cell; clew verify --strict --json",
            "expected": "HASH_MISMATCH",
            "observed": outcome_of(tampered, claim_id),
            "ok": outcome_of(tampered, claim_id) == "HASH_MISMATCH",
        },
        {
            "command": "git checkout -- <csv>; clew verify --strict --json",
            "expected": "OK",
            "observed": outcome_of(restored, claim_id),
            "ok": outcome_of(restored, claim_id) == "OK",
        },
        {
            "command": "clew bundle verify .scitex/clew/evidence-bundle.json --project-root <clone>",
            "expected": "OK",
            "ok": bundle_rc == 0 and "OK" in bundle_text,
        },
    ]
    return rows
