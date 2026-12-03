#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: scripts/cohorts/_shared/prompts/clew_submit.py
"""Cohort submit command — the pre-submission GATE + finalization step.

The cohort solver runs THIS to finalize its work, instead of typing the
bare ``DONE`` token. It is the paper-side half of the operator-designed
submission-gate architecture (scitex-dev PR #285, ``feat/submission-gate``):

    solver drafts  /workdir/submission/submission.json
        │
        └─▶ python /workdir/.scitex/clew_submit.py [/workdir]
                │  PRE-submission hook = GATE
                ├─ scitex-dev gate --stage=pre-submission <workdir> --json
                │     exit 2 / blocking==true → print each finding's fix_hint,
                │                               exit non-zero (NO finalize).
                │                               Solver fixes + re-runs.
                │     exit 0 (pass/advisory)  → FINALIZE.
                └─▶ FINALIZE: write <workdir>/submission/.accepted marker +
                    print the completion SENTINEL. Only now does the run's
                    poll-guard (which watches the marker) report SUCCESS, and
                    only now does the SAC autonomous loop's ``drive_until``
                    sentinel match → the run ends → post-submission scoring
                    (host-side, unchanged) runs against the gated submission.

Why a marker + sentinel instead of the old ``DONE``:
    ``DONE`` let the solver self-declare completion with zero validation —
    it could "finish" with broken provenance (clew claims but ``runs==0``,
    empty DAG). The gate makes completion CONDITIONAL on real provenance,
    and the finalize marker is what the launcher's poll-guard waits for, so
    an ungated ``submission.json`` can no longer end the run.

Graceful degradation (gate CLI not yet on PATH — #285 not synced to the
solver SIF):
    Controlled by ``CLEW_GATE_REQUIRED`` (default ``1`` = REQUIRED):
      - REQUIRED (default): a missing ``scitex-dev`` gate CLI is FATAL — we
        do NOT finalize and do NOT print the sentinel. A missing gate must
        never silently pass an ungated submission. The run then times out
        fail-loud (poll-guard never sees the marker).
      - ``CLEW_GATE_REQUIRED=0``: the gate is SKIPPED with a loud warning
        and the submission is finalized anyway — this restores the pre-gate
        baseline-style completion for a run deliberately launched without
        the gate. Opt-in only; documented.

DAG-figure requirement (ship the provenance figure WITH the submission):
    Controlled by ``CLEW_REQUIRE_DAG_FIGURE`` (default ``1`` = REQUIRED).
    After the scitex-dev gate PASSES and BEFORE the accept marker is
    written, the submission dir must contain a clew DAG figure — any ONE of
    ``submission/dag.mmd`` / ``submission/dag.svg`` / ``submission/dag.png``
    (a non-empty file). The figure is the solver's OWN clew verification
    DAG: ``clew print-mermaid --claims`` builds the claims graph by
    re-hashing the referenced files, so a source-connected claim graph
    renders GREEN. Requiring it forces the solver to actually ground its
    work AND ships the provenance figure with the accepted submission.
    ``CLEW_REQUIRE_DAG_FIGURE=0`` opts out (mirrors the ``CLEW_GATE_REQUIRED``
    switch). The check sits in the GATED finalize path; a fully ungated
    baseline run (``CLEW_GATE_REQUIRED=0``) skips it along with the gate.

Exit codes:
    0  accepted — gate passed (or skipped via CLEW_GATE_REQUIRED=0) and the
       DAG-figure requirement satisfied; marker written + sentinel printed.
    2  BLOCKED  — an enforced gate check failed; fix_hints printed.
    3  no draft — <workdir>/submission/submission.json missing.
    4  gate CLI missing while CLEW_GATE_REQUIRED=1 (fail-closed).
    5  gate ran but its report was unparseable / half-enforced (fail-closed).
    6  no DAG figure — gate passed but submission/dag.{mmd,svg,png} is
       missing/empty while CLEW_REQUIRE_DAG_FIGURE=1 (fail-closed).

Pure stdlib; no third-party imports (runs in the stripped solver env too).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

# The token the SAC autonomous loop's ``drive_until`` matches to end the
# run. Printed ONLY on a finalized (gate-passed) submission. Kept in sync
# with scripts/cohorts/_shared/spec/_emit.py::COMPLETION_SENTINEL.
COMPLETION_SENTINEL = "CLEW_SUBMISSION_ACCEPTED"

_STAGE = "pre-submission"
_SUBMISSION_REL = Path("submission") / "submission.json"
_MARKER_REL = Path("submission") / ".accepted"

# The clew verification DAG figure the solver must ship WITH its submission.
# Any ONE of these (non-empty) satisfies the requirement: ``dag.mmd`` is the
# no-matplotlib floor (``clew print-mermaid --claims`` writes Mermaid text to
# stdout); ``dag.svg`` / ``dag.png`` are the rasterized renders (host-side
# render_dag.py, or ``clew print-mermaid --format svg|png``, which need
# matplotlib). Order is the preference used only for the "present" message.
_DAG_FIGURE_NAMES = ("dag.mmd", "dag.svg", "dag.png")


def _gate_cli() -> str | None:
    """Return the ``scitex-dev`` executable on PATH, or None."""
    return shutil.which(os.environ.get("CLEW_GATE_CLI", "scitex-dev"))


def _run_gate(cli: str, workdir: Path) -> tuple[int, dict | None, str]:
    """Run ``scitex-dev gate --stage=pre-submission <workdir> --json``.

    Returns (exit_code, parsed_report_or_None, raw_combined_output).
    """
    proc = subprocess.run(
        [cli, "gate", f"--stage={_STAGE}", str(workdir), "--json"],
        capture_output=True,
        text=True,
    )
    raw = (proc.stdout or "") + (proc.stderr or "")
    report: dict | None = None
    # The JSON report is on stdout; be tolerant of trailing log lines.
    for line in (proc.stdout or "").splitlines():
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                report = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
    if report is None and proc.stdout:
        try:
            report = json.loads(proc.stdout)
        except json.JSONDecodeError:
            report = None
    return proc.returncode, report, raw


def _print_findings(report: dict) -> None:
    """Render every finding's message + fix_hint to the solver."""
    for check in report.get("checks", []):
        cid = check.get("id", "?")
        if check.get("ran") is False:
            reason = check.get("skipped_reason") or "not run"
            print(f"  - {cid}: skipped ({reason})")
            continue
        blocked = check.get("blocked")
        passed = check.get("passed")
        tag = "BLOCK" if blocked else ("fail" if passed is False else "ok")
        enforced = " [enforced]" if check.get("enforced") else ""
        print(f"  - {cid}: {tag}{enforced}")
        for f in check.get("findings", []):
            sev = f.get("severity", "error")
            print(f"      {sev}: {f.get('message', '')}")
            hint = f.get("fix_hint")
            if hint:
                print(f"      fix: {hint}")


def _config_enforced_ids(report: dict) -> set[str] | None:
    """Return the ENFORCE id set from the config the gate actually used.

    The gate report names the config file it resolved (``config_source``);
    we read its ``gate.enforce`` list so the half-enforced check reflects
    THIS arm's per-arm enforce policy (scitex enforces clew + dataset;
    plain enforces only dataset — the launcher seeds a per-arm
    ``<workdir>/.scitex/dev/config.yaml``). Returns ``None`` when the set
    can't be determined (no config_source, unreadable, or PyYAML absent) —
    the caller then skips the half-enforced guard, matching the gate's own
    fail-open-on-unreadable-config behaviour.
    """
    src = report.get("config_source")
    if not src:
        return None
    try:
        import yaml  # available wherever `scitex-dev gate` itself ran
    except Exception:
        return None
    try:
        data = yaml.safe_load(Path(src).read_text(encoding="utf-8")) or {}
    except Exception:
        return None
    gate = data.get("gate") if isinstance(data, dict) else None
    enforce = gate.get("enforce") if isinstance(gate, dict) else None
    if isinstance(enforce, str):
        return {enforce}
    if isinstance(enforce, (list, tuple)):
        return {str(x) for x in enforce}
    return set()


def _assert_fully_enforced(report: dict) -> list[str]:
    """Return the enforced ids that are MISSING from the report.

    An id the config ENFORCES but that never ran (its leaf package isn't
    installed in the gate's env, so the check wasn't discovered) is a
    half-enforced gate — the gate would silently pass a submission the
    missing check should have blocked. We treat that as fail-closed. The
    expected set is THIS arm's ``gate.enforce`` (see
    :func:`_config_enforced_ids`), so the plain arm — which enforces only
    ``dataset-submission-format`` — is NOT flagged for an absent/advisory
    ``clew-source-reachability``.
    """
    expected = _config_enforced_ids(report)
    if not expected:
        return []
    ran_ids = {c.get("id") for c in report.get("checks", []) if c.get("ran") is True}
    return [cid for cid in sorted(expected) if cid not in ran_ids]


def _find_dag_figure(workdir: Path) -> Path | None:
    """Return the first NON-EMPTY clew DAG figure under <workdir>/submission/.

    Accepts any of :data:`_DAG_FIGURE_NAMES`. A file that exists but is empty
    (0 bytes) does NOT count — an empty figure proves nothing. Returns None
    when none is present. Pure filesystem check (no third-party imports), so
    it runs in the stripped solver env too.
    """
    subdir = workdir / "submission"
    for name in _DAG_FIGURE_NAMES:
        f = subdir / name
        try:
            if f.is_file() and f.stat().st_size > 0:
                return f
        except OSError:
            continue
    return None


def _finalize(workdir: Path, *, gate_skipped: bool, report: dict | None) -> None:
    """Write the accept marker + print the completion sentinel."""
    marker = workdir / _MARKER_REL
    marker.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "accepted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "stage": _STAGE,
        "gate_skipped": gate_skipped,
        "config_source": (report or {}).get("config_source"),
        "submission": str(_SUBMISSION_REL),
    }
    marker.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"[clew_submit] finalized: wrote {marker}")
    # The sentinel MUST be on its own line — the SAC drive_until substring
    # match keys on it, and the solver echoes it in its reply to end the run.
    print(COMPLETION_SENTINEL)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    workdir = Path(argv[0]).resolve() if argv else Path("/workdir")

    submission = workdir / _SUBMISSION_REL
    if not submission.is_file():
        print(
            f"[clew_submit] ERROR: no draft submission at {submission}.\n"
            f"  Write your claims to {submission} first, then re-run this "
            f"command to submit.",
            file=sys.stderr,
        )
        return 3

    gate_required = os.environ.get("CLEW_GATE_REQUIRED", "1") != "0"
    cli = _gate_cli()

    if cli is None:
        if gate_required:
            print(
                "[clew_submit] FATAL: the `scitex-dev` submission gate CLI is "
                "not on PATH, and CLEW_GATE_REQUIRED=1 (default).\n"
                "  A missing gate must NOT silently pass an ungated "
                "submission, so this submission is NOT finalized.\n"
                "  Fix: ensure scitex-dev (>=0.26.0) + scitex-clew + "
                "scitex-dataset are installed in this env (the gate discovers "
                "leaf checks via entry points in the SAME env as scitex-dev).\n"
                "  To deliberately run WITHOUT the gate (baseline-style), "
                "re-launch with CLEW_GATE_REQUIRED=0.",
                file=sys.stderr,
            )
            return 4
        print(
            "[clew_submit] WARNING: `scitex-dev` gate CLI not found and "
            "CLEW_GATE_REQUIRED=0 — SKIPPING the pre-submission gate and "
            "finalizing anyway (baseline-style, ungated run).",
            file=sys.stderr,
        )
        _finalize(workdir, gate_skipped=True, report=None)
        return 0

    print(
        f"[clew_submit] running pre-submission gate: {cli} gate "
        f"--stage={_STAGE} {workdir} --json"
    )
    code, report, raw = _run_gate(cli, workdir)

    if report is None:
        # Fail closed: the gate ran but we cannot read its verdict.
        print(
            f"[clew_submit] FATAL: could not parse the gate JSON report "
            f"(exit={code}); failing closed — submission NOT finalized.\n"
            f"  Raw gate output:\n{raw}",
            file=sys.stderr,
        )
        return 5

    missing = _assert_fully_enforced(report)
    if missing:
        print(
            "[clew_submit] FATAL: the gate is HALF-ENFORCED — expected "
            f"checks not registered/run in this env: {missing}.\n"
            "  The leaf package(s) owning those checks are not importable in "
            "the same env as scitex-dev, so they would silently NOT block.\n"
            "  Fix: install scitex-clew / scitex-dataset alongside scitex-dev. "
            "Failing closed — submission NOT finalized.",
            file=sys.stderr,
        )
        return 5

    if report.get("blocking"):
        print("[clew_submit] SUBMISSION REJECTED by the pre-submission gate:")
        _print_findings(report)
        print(
            "[clew_submit] Fix the issues above (see each `fix:` hint), "
            "update your submission, then re-run this command. Do NOT report "
            "completion until this command finalizes.",
            file=sys.stderr,
        )
        return 2

    # exit 0 = pass or advisory-only failures. Surface advisories for the
    # solver's record, then finalize.
    advisories = [
        c
        for c in report.get("checks", [])
        if c.get("ran") and c.get("passed") is False and not c.get("enforced")
    ]
    if advisories:
        print("[clew_submit] gate PASSED with advisory (non-blocking) findings:")
        _print_findings(report)
    else:
        print("[clew_submit] gate PASSED.")

    # --- DAG-figure gate (post-gate, pre-finalize) -----------------------
    # The scitex-dev provenance gate has PASSED. Before finalizing, require
    # the solver's OWN clew verification DAG to ship WITH the submission.
    # Rationale: `clew print-mermaid --claims` builds the claims DAG by
    # re-hashing the referenced files, so a claim node renders GREEN only
    # when its source still hashes to the registered value. Requiring the
    # figure therefore forces the solver to actually ground its work, and it
    # ships the provenance figure alongside the accepted submission. Gated by
    # CLEW_REQUIRE_DAG_FIGURE (default "1"=required; "0" opts out), mirroring
    # CLEW_GATE_REQUIRED above.
    if os.environ.get("CLEW_REQUIRE_DAG_FIGURE", "1") != "0":
        figure = _find_dag_figure(workdir)
        if figure is None:
            names = ", ".join(f"submission/{n}" for n in _DAG_FIGURE_NAMES)
            print(
                "[clew_submit] SUBMISSION REJECTED: the pre-submission gate "
                "passed, but no clew DAG figure is present.\n"
                f"  Expected a non-empty file at one of: {names}.\n"
                "  The verification DAG is your source-connected claim graph "
                "and must ship with the submission.\n"
                "  Fix: render the verification DAG in-place and save it, e.g.\n"
                f"    clew print-mermaid --claims > {workdir / 'submission' / 'dag.mmd'}\n"
                "  (this re-hashes the real files, so a GREEN graph proves your "
                "claims reach real sources). Optionally add the rasterized "
                "image via\n"
                f"    clew print-mermaid --claims --format svg -o {workdir / 'submission' / 'dag.svg'}\n"
                "  (needs matplotlib). Then re-run this submit command. To "
                "submit WITHOUT the figure, re-launch with "
                "CLEW_REQUIRE_DAG_FIGURE=0.",
                file=sys.stderr,
            )
            return 6
        print(f"[clew_submit] clew DAG figure present: {figure}")

    _finalize(workdir, gate_skipped=False, report=report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# EOF
