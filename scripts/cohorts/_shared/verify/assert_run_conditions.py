#!/usr/bin/env python3
# File: scripts/cohorts/_shared/verify/assert_run_conditions.py
"""Assert that a capsule run's DECLARED conditions actually took effect.

Two stages, both fail-loud:

``--stage preflight``  (before ``sac agents start``, no compute burnt yet)
    * ``skills_resolved``  — the EMITTED spec's ``claude.skills`` equals the
      arm's policy set (scitex: ``["scitexification"]``; plain: ``[]``).
    * ``arm_separation``   — POSITIVE CONTROL: the plain baseline must carry
      ZERO scitex-only markers; the treatment must carry its required ones.
    * ``model_pin``        — the emitted ``claude.model`` matches this run's
      declared model.

``--stage postflight`` (after the solve, from the persisted transcripts)
    * ``model_served``     — the API-returned ``message.model`` harvested from
      ``<rundir>/sessions/**/*.jsonl`` satisfies the pin. This is the only
      authoritative record of what actually ran.

Both stages MERGE their verdicts into ``submission/run_manifest.json`` under
``assertions``; postflight additionally fills ``engine.model`` /
``engine.model_observed`` with the SERVED facts. Historical manifests are
never touched — this applies to future runs only.

Every verdict is three-valued (matched / mismatched / could-not-determine)
and ONLY ``matched`` passes: an absent session JSONL means unknown, not pass.
Collapsing unknown into pass is the exact bug this script exists to kill.

Exit codes
    0  every check matched (or the guard was explicitly disabled)
    8  preflight assertion failed  (mismatch or could-not-determine)
    9  postflight assertion failed (mismatch or could-not-determine)
    2  usage error

Escape hatch: ``CLEW_SKIP_RUN_ASSERT=1`` disables the guard for a deliberate
degraded run. It prints a loud WARN and records ``assertions.skipped`` in the
manifest, so a skipped run is never mistaken for a verified one.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Both sibling dirs go on sys.path EXPLICITLY (the spec/ one is needed for
# the generator-default lookup in _generator_default_model). Relying on
# another module's import side effect breaks the moment an import sorter
# reorders the `from` lines below — which it did once already.
_HERE = Path(__file__).resolve().parent
_SPEC_DIR = _HERE.parent / "spec"
for _d in (_HERE, _SPEC_DIR):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from _run_conditions import (
    check_arm_separation,
    check_model_pin,
    check_model_served,
    check_skills,
    harvest_served_models,
    read_spec,
    served_model,
    spec_model,
    summarize,
)

PREFLIGHT_RC = 8
POSTFLIGHT_RC = 9
_STAGE_RC = {"preflight": PREFLIGHT_RC, "postflight": POSTFLIGHT_RC}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_manifest(path: Path) -> dict[str, Any]:
    """Read run_manifest.json, or ``{}`` when absent/unreadable."""
    try:
        data = json.loads(path.read_text())  # stx-allow: STX-IO006
    except Exception:  # noqa: BLE001 - a missing manifest is a normal state
        return {}
    return data if isinstance(data, dict) else {}


def save_manifest(path: Path, manifest: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(manifest, indent=2, sort_keys=True)  # stx-allow: STX-IO006
    path.write_text(body + "\n")


def _generator_default_model() -> str | None:
    """The spec generator's own declared default for ``--claude-model``.

    Read from ``spec/_args.py`` rather than duplicated here, so this stays a
    single source of truth. It is what a run with no override genuinely
    declares, which keeps the preflight a real comparison (spec-on-disk vs
    generator policy) instead of a demand that every invocation set an env
    var — a guard that blocks correct runs gets switched off.
    """
    try:
        from _args import build_argparser

        return build_argparser().get_default("claude_model") or None
    except Exception:  # noqa: BLE001 - absent generator -> honestly unknown
        return None


def declared_model(env: Mapping[str, str]) -> str | None:
    """This run's stated model intent, most explicit source first.

    ``$CLEW_EXPECTED_MODEL`` is the declaration knob (``_gen_model_args.sh``
    exports it with exactly the value it passes to ``--claude-model``);
    ``$CLEW_CLAUDE_MODEL`` is the operator's override; then the generator's
    own default. ``None`` only when even the generator cannot be consulted —
    reported as could-not-determine, never as a pass.
    """
    for key in ("CLEW_EXPECTED_MODEL", "CLEW_CLAUDE_MODEL"):
        value = env.get(key)
        if value:
            return value
    return _generator_default_model()


def run_preflight(args, env: Mapping[str, str]) -> list:
    spec, reason = read_spec(args.spec)
    source = str(args.spec) if args.spec else None
    return [
        check_skills(arm=args.arm, spec=spec, source=source, unknown_reason=reason),
        check_arm_separation(
            arm=args.arm,
            spec=spec,
            repo_root=args.repo_root,
            source=source,
            unknown_reason=reason,
        ),
        check_model_pin(
            spec=spec,
            declared=declared_model(env),
            source=source,
            unknown_reason=reason,
        ),
    ]


def _pinned_model(args, manifest: Mapping[str, Any]) -> str | None:
    """The pin to compare the served model against: manifest first (recorded
    at run start, before anything could drift), spec as the fallback."""
    engine = manifest.get("engine")
    if isinstance(engine, dict) and engine.get("model_pinned"):
        return str(engine["model_pinned"])
    spec, _reason = read_spec(args.spec)
    return spec_model(spec)


def run_postflight(args, manifest: dict[str, Any]) -> list:
    sessions_dir = Path(args.capsule_rundir) / "sessions"
    harvest = harvest_served_models(sessions_dir)
    check = check_model_served(
        pinned=_pinned_model(args, manifest),
        harvest=harvest,
        source=str(sessions_dir),
    )
    # Record the SERVED facts. engine.model is the harvested value — the
    # authoritative one — and stays null when zero or several models appear,
    # with the full breakdown preserved in engine.model_observed.
    engine = manifest.setdefault("engine", {})
    if isinstance(engine, dict):
        engine["model"] = served_model(harvest)
        engine["model_source"] = "session_jsonl" if harvest.get("counts") else None
        engine["model_observed"] = harvest
    return [check]


def _report(stage: str, checks, summary) -> None:
    print(f"[assert_run_conditions] stage={stage} ok={summary['ok']}", file=sys.stderr)
    for check in checks:
        line = (
            f"  [{check['status']}] {check['check']}: expected="
            f"{check['expected']!r} observed={check['observed']!r}"
        )
        print(line, file=sys.stderr)
        print(f"      {check['detail']}", file=sys.stderr)


def _fatal_banner(stage: str, summary, rc: int) -> None:
    print(file=sys.stderr)
    print(
        f"FATAL [assert_run_conditions/{stage}]: run conditions NOT verified.",
        file=sys.stderr,
    )
    if summary["mismatched"]:
        print(f"  MISMATCHED       : {summary['mismatched']}", file=sys.stderr)
    if summary["undetermined"]:
        print(f"  COULD-NOT-DETERMINE: {summary['undetermined']}", file=sys.stderr)
        print(
            "  (unknown is NOT a pass — an un-observed condition is exactly "
            "how an opus run wore a haiku label for three days)",
            file=sys.stderr,
        )
    print(
        "  Deliberate degraded run? export CLEW_SKIP_RUN_ASSERT=1 (records "
        "assertions.skipped in the manifest).",
        file=sys.stderr,
    )
    print(f"  exiting {rc}", file=sys.stderr)


def build_argparser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="assert_run_conditions",
        description=(
            "Assert a capsule run's declared conditions (arm skill set, arm "
            "separation, model pin, served model) actually took effect. "
            "Fails loud; unknown is never a pass."
        ),
    )
    parser.add_argument("--stage", choices=("preflight", "postflight"), required=True)
    parser.add_argument("--capsule-rundir", type=Path, required=True)
    parser.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="run_manifest.json (default: <capsule-rundir>/submission/run_manifest.json).",
    )
    parser.add_argument("--spec", type=Path, default=None, help="Emitted spec.yaml.")
    parser.add_argument("--arm", default=None, help="scitex | plain.")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Harness repo root (for the scitex method-block probe).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_argparser().parse_args(argv)
    env = os.environ
    manifest_path = args.manifest or (
        Path(args.capsule_rundir) / "submission" / "run_manifest.json"
    )
    manifest = load_manifest(manifest_path)

    if env.get("CLEW_SKIP_RUN_ASSERT", "0") == "1":
        print(
            f"[assert_run_conditions] WARN: CLEW_SKIP_RUN_ASSERT=1 — NOT "
            f"verifying {args.stage} run conditions. This run is UNVERIFIED.",
            file=sys.stderr,
        )
        block = manifest.setdefault("assertions", {})
        block[args.stage] = {
            "skipped": True,
            "checked_at_utc": _now(),
            "reason": "CLEW_SKIP_RUN_ASSERT=1",
        }
        save_manifest(manifest_path, manifest)
        return 0

    if args.stage == "preflight":
        checks = run_preflight(args, env)
    else:
        checks = run_postflight(args, manifest)

    summary = summarize(checks)
    block = manifest.setdefault("assertions", {})
    block[args.stage] = {
        "skipped": False,
        "checked_at_utc": _now(),
        "checks": list(checks),
        "summary": summary,
    }
    save_manifest(manifest_path, manifest)
    _report(args.stage, checks, summary)

    if summary["ok"]:
        return 0
    rc = _STAGE_RC[args.stage]
    _fatal_banner(args.stage, summary, rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())

# EOF
