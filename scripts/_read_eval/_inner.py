"""In-container half of the E4 packet builder (runs under the image's agent venv).

    python _inner.py export MODE OUT_JSON SLICE_DIR

Run in a planted COPY of an E3 project (``/work/project`` + its cloned
store). Writes the **Clew-condition material** -- what a reviewer of the
project gets from Clew -- into ``SLICE_DIR``:

* ``evidence-report.json``  Clew's evidence report (``clew export-evidence``,
                   contract ``scitex-live-paper.evidence-report``), unedited.
                   The reader gets the review OVER it through
                   scitex-live-paper's MCP tools (``live_paper_evidence_review``
                   / ``live_paper_evidence_claim``, served in the reader's run;
                   ``_launch.CLEW_MCP``), so every per-claim request is a
                   logged tool call.

The live-paper reviewer export over the same report (``export-review``,
``review.json`` + ``review.txt``: every registered claim with its evidence
state, reason, source, locator and minimal evidence graph, needs-inspection
first) is written next to ``OUT_JSON`` (``review/``) for the key, never into
the packet: it is exactly what ``live_paper_evidence_review`` returns.

``OUT_JSON`` gets the machine-readable side (never shown to a reader): the
verdict JSON of ``clew verify [--strict]`` (MODE ``strict`` / ``default``: the
verdict E3 scored this project on), the active claims as registered after
the plant, the failing claims (else every claim: the focus), each focus
claim's slice JSON (sizes), the review's counts and needs-inspection claims,
and every command's exit code.

Plain json on purpose: the instrument must not record itself into the store.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/e3bin")
from _inner import _active, _claims

PROJECT = "/work/project"
#: The provider report the reader's MCP tools read (packet top level).
EVIDENCE_REPORT = "evidence-report.json"


def _dump(path: str, obj) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, indent=1, default=str)  # stx-allow: STX-IO006
    Path(path).write_text(text + "\n")


def _clew(args: list[str]) -> dict:
    """Clew's FULL output (no truncation: a packet is what the reader reads)."""
    p = subprocess.run(["clew", *args], cwd=PROJECT, capture_output=True, text=True, timeout=900, check=False)  # fmt: skip
    return {"argv": args, "rc": p.returncode, "stdout": p.stdout, "stderr": p.stderr}


def _json(args: list[str]) -> dict:
    row = _clew([*args, "--json"])
    try:
        row["json"] = json.loads(row["stdout"])  # stx-allow: STX-IO006
    except ValueError:
        row["json"] = None
    return row


def failing_claims(verdict_json: dict | None) -> list[str]:
    """Claims the verdict reports as failing (an ERROR outcome; a warning,
    e.g. VALUE_UNCHECKED under the default verify, is not a failure) — the
    same rule as E3's ``_score.reported``."""
    rows = (verdict_json or {}).get("claims") or []
    return sorted(r["claim_id"] for r in rows if r.get("outcome") != "OK" and r.get("severity") != "warning")  # fmt: skip


def _run(argv: list[str]) -> int:
    p = subprocess.run(argv, cwd=PROJECT, capture_output=True, text=True, timeout=900, check=False)  # fmt: skip
    return p.returncode


def review(slice_dir: Path, plan_dir: Path) -> dict:
    """Clew's evidence report into the packet; the live-paper reviewer
    export over it into ``plan_dir/review`` (for the key)."""
    ev = slice_dir / EVIDENCE_REPORT
    rcs = {"export_evidence": _run(["clew", "export-evidence", "--out", str(ev), "--project-root", PROJECT])}  # fmt: skip
    rev_dir = plan_dir / "review"
    rev_dir.mkdir(parents=True, exist_ok=True)
    for fmt, ext in (("json", "json"), ("text", "txt")):
        out = rev_dir / f"review.{ext}"
        rcs[f"review_{fmt}"] = _run(["scitex-live-paper", "export-review", "--evidence-report", str(ev),
                                     "--format", fmt, "--out", str(out), "-y"])  # fmt: skip
    rj = rev_dir / "review.json"
    doc = json.loads(rj.read_text()) if rj.is_file() else {}  # stx-allow: STX-IO006
    return {"rc": rcs, "provider": doc.get("provider"), "counts": doc.get("counts"),
            "needs_inspection": [c.get("claim_id") for c in doc.get("needs_inspection") or []]}  # fmt: skip


def export(mode: str, out: str, slice_dir: str) -> None:
    flag = ["--strict"] if mode == "strict" else []
    d = Path(slice_dir)
    d.mkdir(parents=True, exist_ok=True)
    claims = _active(_claims())
    verdict = _json(["verify", *flag])
    failing = failing_claims(verdict.get("json"))
    focus = failing or sorted(c["claim_id"] for c in claims)
    slices = {cid: _json(["slice", cid, "--level", "1"]).get("json") for cid in focus}
    rev = review(d, Path(out).parent)
    _dump(out, {"mode": mode, "verdict_rc": verdict["rc"], "verdict": verdict.get("json"),
                "claims": claims, "failing": failing, "focus": focus,
                "commands_rc": {"verify": verdict["rc"], **rev["rc"]},
                "review": rev, "slices": slices})  # fmt: skip


if __name__ == "__main__":
    if sys.argv[1] != "export":
        raise SystemExit(f"unknown command {sys.argv[1]!r}")
    export(sys.argv[2], sys.argv[3], sys.argv[4])
