"""Assemble ``self-proof.json`` + ``self-proof.md`` from a self-proof run directory.

The run directory is written by ``scripts/make/self-proof.sh``:

    steps.jsonl                     one {"step", "rc", "seconds"} per step
    sha, total_seconds              the proved commit; wall time
    committed_claims.json           config/claims.json at the ref
    regenerated_claims.json         config/claims.json after make paper-evidence
    committed_claims_rendered.tex   claims_rendered.tex at the ref
    compiled_claims_rendered.tex    claims_rendered.tex after make compile
    verify-paper.json               clew verify --strict --json (whole paper)
    box1_tampered.json / box1_restored.json
    logs/<step>.log                 every step's output
    manuscript.pdf, supplementary.pdf
    versions.jsonl                  scitex packages per interpreter
    tracked_changes.txt / .diff     git status --porcelain / git diff after the run

Nothing is re-judged here that clew judged: claim outcomes are clew's.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import platform
import socket
import subprocess
from pathlib import Path

from scripts._enforce._common import read_source, write_source

from . import _compare

SCHEMA = "paper-scitex-clew/self-proof/v1"
BOX_CLAIM = "e3_reached_correct"


def _text(path: Path) -> str:
    return read_source(path, errors="replace") if path.is_file() else ""


def _json(path: Path) -> dict | None:
    text = _text(path)
    if not text.strip():
        return None
    try:
        return json.loads(text)  # stx-allow: STX-IO006 (tool output, not data)
    except json.JSONDecodeError:
        return None


def _steps(run: Path) -> dict[str, dict]:
    out = {}
    for line in _text(run / "steps.jsonl").splitlines():
        if line.strip():
            row = json.loads(line)  # stx-allow: STX-IO006 (run log)
            out[row["step"]] = {"rc": row["rc"], "seconds": row["seconds"]}
    return out


def _pdf(path: Path) -> dict | None:
    if not path.is_file():
        return None
    data = path.read_bytes()  # stx-allow: STX-IO017 (hash only)
    info = {
        "file": path.name,
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
    }
    try:
        meta = subprocess.run(
            ["pdfinfo", str(path)], capture_output=True, text=True, check=True
        )
        for line in meta.stdout.splitlines():
            if line.startswith("Pages:"):
                info["pages"] = int(line.split()[1])
    except (OSError, subprocess.CalledProcessError):
        pass
    return info


def _versions(run: Path) -> list[dict]:
    rows = []
    for line in _text(run / "versions.jsonl").splitlines():
        if line.strip():
            rows.append(json.loads(line))  # stx-allow: STX-IO006 (run log)
    return rows


def _engine_version(run: Path) -> str | None:
    text = _text(run / "scitex_writer_version.tex")
    for token in text.replace("{", " ").replace("}", " ").split():
        if token[:1].isdigit() and token.count(".") >= 2:
            return token
    return None


def build(run: Path, *, repo: str, ref: str, work: str, store: str) -> dict:
    """The receipt dict (verdict included) for one run directory."""
    steps = _steps(run)
    verify = _json(run / "verify-paper.json")
    claims = [
        {
            "claim_id": c.get("claim_id"),
            "outcome": c.get("outcome"),
            "value": c.get("claim_value"),
        }
        for c in (verify or {}).get("claims", [])
    ]
    n_ok = sum(c["outcome"] == "OK" for c in claims)
    committed = _json(run / "committed_claims.json") or {}
    regenerated = _json(run / "regenerated_claims.json") or {}
    n_committed = len(_compare.claim_values(committed))
    value_drift = _compare.claim_drift(committed, regenerated) if regenerated else None
    committed_tex = _text(run / "committed_claims_rendered.tex")
    compiled_tex = _text(run / "compiled_claims_rendered.tex")
    render_drift = (
        _compare.rendered_drift(committed_tex, compiled_tex) if compiled_tex else None
    )
    tracked = _compare.tracked_changes(
        _text(run / "tracked_changes.txt"), _text(run / "tracked_changes.diff")
    )
    logs = run / "logs"
    box = _compare.box1(
        claim_id=BOX_CLAIM,
        slice_rc=steps.get("box1-slice", {}).get("rc"),
        slice_text=_text(logs / "box1-slice.log"),
        compare_rc=steps.get("box1-slice-compare", {}).get("rc"),
        compare_text=_text(logs / "box1-slice-compare.log"),
        tampered=_json(run / "box1_tampered.json"),
        restored=_json(run / "box1_restored.json"),
        bundle_rc=steps.get("box1-bundle-verify", {}).get("rc"),
        bundle_text=_text(logs / "box1-bundle-verify.log"),
    )
    pdfs = [
        p for p in (_pdf(run / "manuscript.pdf"), _pdf(run / "supplementary.pdf")) if p
    ]
    failures = [f"step {k} exited {v['rc']}" for k, v in steps.items() if v["rc"] != 0]
    if not claims:
        failures.append("no clew verify result")
    if n_ok != len(claims):
        failures.append(f"{len(claims) - n_ok} claim(s) not OK")
    if claims and len(claims) != n_committed:
        failures.append(f"{len(claims)} claims verified but {n_committed} committed")
    if value_drift is None or value_drift:
        failures.append(
            "claim values drifted" if value_drift else "no regenerated claims.json"
        )
    if render_drift is None or render_drift:
        failures.append(
            "compiled values drifted"
            if render_drift
            else "no compiled claims_rendered.tex"
        )
    if tracked["drift"]:
        failures.append(f"{len(tracked['drift'])} tracked file(s) changed by the run")
    failures += [f"Box 1: {r['command']}" for r in box if not r["ok"]]
    if len(pdfs) != 2:
        failures.append("manuscript and supplementary PDFs not both built")
    return {
        "schema": SCHEMA,
        "verdict": "PASS" if not failures else "FAIL",
        "failures": failures,
        "finished_at": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"),
        "source": {"repo": repo, "ref": ref, "commit": _text(run / "sha").strip()},
        "host": {
            "hostname": socket.gethostname(),
            "platform": platform.platform(),
            "work_dir": work,
            "store": store,
        },
        "claims": {
            "committed": n_committed,
            "verified": len(claims),
            "ok": n_ok,
            "rendered_in_pdf": _compare.rendered_claim_count(compiled_tex),
            "verdicts": claims,
        },
        "drift": {
            "values": value_drift,
            "compiled": render_drift,
            "tracked_files": tracked,
        },
        "box1": box,
        "pdfs": pdfs,
        "versions": {
            "interpreters": _versions(run),
            "writer_engine_vendored": _engine_version(run),
        },
        "durations_s": {
            "steps": {k: v["seconds"] for k, v in steps.items()},
            "total": int(_text(run / "total_seconds").strip() or 0),
        },
    }


def render(r: dict) -> str:
    c, d = r["claims"], r["drift"]
    when = r["finished_at"][:10]
    n_val = "n/a" if d["values"] is None else len(d["values"])
    n_cmp = "n/a" if d["compiled"] is None else len(d["compiled"])
    lines = [
        f"# Self-proof: {r['verdict']}",
        "",
        f"self-proof: {c['ok']}/{c['committed']} claims re-derived from a fresh checkout on {when}",
        "",
        f"- Commit: `{r['source']['commit']}` (ref `{r['source']['ref']}`)",
        f"- Host: {r['host']['hostname']}; store: {r['host']['store']}",
        f"- clew verify --strict: {c['ok']} OK of {c['verified']} (committed: {c['committed']}; rendered in the PDF: {c['rendered_in_pdf']})",
        f"- Drift: {n_val} claim value(s), {n_cmp} compiled value(s), "
        f"{len(d['tracked_files']['drift'])} tracked file(s) "
        f"({len(d['tracked_files']['new_run_ids'])} output(s) changed only by their run id)",
        f"- Total time: {r['durations_s']['total']} s",
        "",
        "| Box 1 command | expected | result |",
        "|---|---|---|",
        *(
            f"| `{b['command']}` | {b['expected']} | "
            f"{'PASS' if b['ok'] else 'FAIL'}{' (' + str(b['observed']) + ')' if 'observed' in b else ''} |"
            for b in r["box1"]
        ),
        "",
        "| PDF | pages | sha256 |",
        "|---|---|---|",
        *(
            f"| {p['file']} | {p.get('pages', '?')} | `{p['sha256']}` |"
            for p in r["pdfs"]
        ),
    ]
    if r["failures"]:
        lines += ["", "Failures:", *(f"- {f}" for f in r["failures"])]
    return "\n".join(lines) + "\n"


def write(run: Path, out: Path, **meta: str) -> dict:
    """Write self-proof.json / .md into ``out`` (and a dated copy under history/)."""
    receipt = build(run, **meta)
    text = json.dumps(receipt, indent=2) + "\n"  # stx-allow: STX-IO006 (receipt)
    write_source(out / "self-proof.json", text)
    write_source(out / "self-proof.md", render(receipt))
    hist = out / "history"
    hist.mkdir(parents=True, exist_ok=True)
    stamp = receipt["finished_at"].replace(":", "").replace("-", "")
    write_source(hist / f"self-proof-{stamp}.json", text)
    return receipt
