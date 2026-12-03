#!/usr/bin/env python3
"""Launch a cohort fleet via SAC-from-SAC POST to the host ``sac listen``.

Cohort-agnostic. For each capsule in ``scripts/cohorts/<x>/capsules.txt``:

1. Render the per-capsule SAC v3 spec by shelling
   ``scripts/cohorts/_shared/spec/generate.py --cohort <X> --capsule
   <id> --dry-run`` (stdout-only — does not touch disk).
2. POST ``{name, caller, spec, overwrite}`` to
   ``${SAC_LISTEN_BASE_URL}/agents`` with ``Authorization: Bearer
   ${SAC_LISTEN_BEARER}``. The host listen runs ``check_spawn`` (ACL
   gate) + ``record_lineage`` (parent→child edge) + shells
   ``sac agent start <name>`` on the bare host. Child SAC capsule
   boots via the bare-host apptainer — sibling SIF, never nested.
3. Capture ``(capsule_id, agent_name, http_status, returncode,
   started_at, error)`` per capsule into the run summary.

This is the SAC-from-SAC replacement for the v0.18-era
bare-apptainer + sbatch fleet runner (PR-RUNNER-V1, removed in commit
086eba6 "clean slate for SAC-from-SAC pivot"). The same 4-bind
isolation contract (capsule / questions / prompts / workdir) is
preserved — the spec emitter and the mount-discipline guard are
unchanged; this script is only the glue.

Why the explicit POST instead of ``sac agents start <name>`` from
inside the SIF: the in-SIF auto-broker (PR #261 on scitex-agent-
container) landed in SAC v0.21.5. SIFs on disk may still be v0.21.0
(no broker hook); the manual POST works on both v0.21.0 and v0.21.5+
so the launcher does not couple to the SIF version.

CLI:
    python scripts/cohorts/_shared/launcher/launch_cohort.py \\
        --cohort A [--limit N] [--dry-run] [--parallel K] \\
        [--caller <agent-name>] [--out <summary.json>]

Env (set by the apptainer runtime when this script runs inside a SAC
SIF — also overridable from the bare host):
    SAC_LISTEN_BASE_URL     required; the host listen URL
    SAC_LISTEN_BEARER       required; bearer auth token
    SAC_NAME                optional; default caller in the POST body

Outputs ``<repo>/runs/cohort_<x>/_launch_summary.json`` with one row
per capsule.

Stdlib-only on purpose (mirrors verify.py / spec/_emit.py): the
agent venv has PyYAML but no heavier HTTP stack.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable


_HERE = Path(__file__).resolve().parent
_SHARED = _HERE.parent

# Re-use the cohort registry from the spec emitter so the launcher
# cannot drift from the spec emitter's view of cohort slugs / capsule
# id patterns. Imported as a sibling module via the same load helper
# pattern used in spec/generate.py.
if str(_SHARED / "spec") not in sys.path:
    sys.path.insert(0, str(_SHARED / "spec"))
from _config import get_cohort  # type: ignore  # noqa: E402

# Typed result dataclasses + the HTTP POST helper live in sibling
# modules so this file stays under the project's per-file line cap.
# Re-exported below so existing consumers keep working unchanged.
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
from _post import DEFAULT_TIMEOUT_S as _DEFAULT_TIMEOUT_S  # noqa: E402
from _post import post_spawn  # type: ignore  # noqa: E402
from _spec_renderer import render_spec  # type: ignore  # noqa: E402
from _types import LaunchOutcome, LaunchResult  # type: ignore  # noqa: E402

# Repo-root anchor SSoT. NEVER count parent directories here -- see
# scripts/_shared/_paths.py. `_HERE` above is already `.parent`, so the old
# `_HERE.parents[4]` in _default_repo_root() was one hop PAST the root and
# resolved OUTSIDE the repository entirely.
_SCRIPTS_DIR = next(
    (
        p
        for p in Path(__file__).resolve().parents
        if (p / "_shared/_paths.py").is_file()
    ),
    None,
)
if _SCRIPTS_DIR is None:
    raise RuntimeError(f"scripts/_shared/_paths.py not found above {__file__}")
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
from _shared._paths import project_root  # noqa: E402


__all__ = [
    "LaunchResult",
    "LaunchOutcome",
    "render_spec",
    "post_spawn",
    "launch_cohort",
    "main",
]


# ---------------------------------------------------------------------------
# Spec rendering — call generate.py --dry-run, parse stdout
# render_spec lives in _spec_renderer.py since 2026-06-04 (line-budget
# split). Re-exported above via __all__ so existing imports continue
# to resolve.
# ---------------------------------------------------------------------------


def _agent_name(cohort_letter: str, capsule_id: str) -> str:
    """Mirror the spec emitter's agent-name convention."""
    return f"clew-cohort-{cohort_letter.lower()}-{capsule_id}"


def _extract_workdir_bind(spec: dict[str, Any]) -> Path | None:
    """Return the host source path of the ``:/workdir`` bind in a rendered spec.

    The spec emitter emits four binds per capsule (``<capsule>:/capsule:ro``,
    ``<questions>:/questions:ro``, ``<prompts>:/prompts:ro``,
    ``<workdir>:/workdir``); only the workdir bind is RW (no ``:ro`` suffix).
    We pre-create the workdir on the host before POST because apptainer's
    bind machinery does NOT auto-create bind sources — a missing source
    raises HTTP 400 ``kind=bind_unresolvable`` at the host listen's
    ``check_spawn`` stage (post PR-1/2/3 fail-loud markers; verified
    2026-06-03 by lead's diagnostic POST after the listen restart that
    surfaced the 48/49 silent-fail batch's true root cause: missing
    per-capsule workdir dirs, NOT apptainer concurrency). The :ro bind
    sources (capsule/questions/prompts) MUST already exist as repo
    content, so they don't need mkdir-ing here.

    Returns None if no matching bind is found — defensive; the caller
    falls back to letting the host listen raise its own
    ``bind_unresolvable`` if the spec shape changes upstream.
    """
    try:
        binds = spec["spec"]["apptainer"]["binds"]
    except (KeyError, TypeError):
        return None
    if not isinstance(binds, list):
        return None
    for entry in binds:
        if not isinstance(entry, str):
            continue
        # Bind shape: "<host_path>:<container_path>[:ro]". The workdir
        # bind is the only one without :ro and with target ``/workdir``.
        parts = entry.split(":")
        if len(parts) == 2 and parts[1] == "/workdir":
            return Path(parts[0])
    return None


# ---------------------------------------------------------------------------
# Cohort iteration + launch
# ---------------------------------------------------------------------------


def _scripts_dir_for(cohort_slug: str) -> str:
    """Map data-side slug → scripts/ side dir name.

    Project convention: ``data/cohort_<letter>_<bench>/`` (long form)
    vs ``scripts/cohorts/<letter>_<bench>/`` (short form, drops the
    ``cohort_`` prefix). This launcher reads the capsule list from
    the scripts/ side, so map the slug down.
    """
    return cohort_slug.removeprefix("cohort_")


def _read_capsule_list(repo_root: Path, cohort_letter: str) -> list[str]:
    """Read scripts/cohorts/<short-slug>/capsules.txt — one capsule id per line.

    Note the path uses the SHORT slug (``a_corebench``) — the data/
    side uses the LONG slug (``cohort_a_corebench``); see
    :func:`_scripts_dir_for`.
    """
    cohort = get_cohort(cohort_letter)
    p = (
        repo_root
        / "scripts" / "cohorts" / _scripts_dir_for(cohort.slug) / "capsules.txt"
    )
    if not p.is_file():
        raise FileNotFoundError(f"capsule list not found: {p}")
    lines = [ln.strip() for ln in p.read_text().splitlines()]
    capsules = [ln for ln in lines if ln and not ln.startswith("#")]
    if not capsules:
        raise RuntimeError(f"capsule list is empty: {p}")
    return capsules


def _classify(http_status: int, body: Any) -> tuple[str, int | None, str | None]:
    """Translate (http, body) → (status, returncode, error) for the row.

    SAC's listen-side ``agents_start`` returns 200 with body
    ``{name, returncode, stdout, stderr}`` on success. 4xx/5xx come
    with either a JSON ``{"error": "..."}`` or a free-text body.
    """
    if http_status == 200 and isinstance(body, dict):
        rc = body.get("returncode")
        if rc == 0:
            return "started", 0, None
        return "rejected", rc if isinstance(rc, int) else None, (
            body.get("stderr") or body.get("error") or "non-zero returncode"
        )
    err: str | None
    if isinstance(body, dict):
        err = body.get("error") or json.dumps(body)[:300]
    else:
        err = str(body)[:300]
    return "error", None, err


def launch_cohort(
    *,
    cohort_letter: str,
    repo_root: Path,
    host_repo_root: Path | None = None,
    workdir_example: Path | None = None,
    limit: int | None = None,
    dry_run: bool = False,
    caller: str | None = None,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
    spawn_opener: Callable[..., Any] | None = None,
    spec_runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    log: Callable[[str], None] | None = None,
) -> LaunchOutcome:
    """Iterate the cohort's capsule list and POST each spawn request.

    ``repo_root`` is the SIF-/local-visible root the launcher itself
    reads (capsules.txt, generate.py). ``host_repo_root`` is the
    bare-host root the spec's bind sources will reference; default
    None lets generate.py resolve it from
    ``$PAPER_SCITEX_CLEW_HOST_ROOT`` env or fall back to
    ``--repo-root``. Inside a SAC SIF for SAC-from-SAC spawn,
    ``host_repo_root`` MUST be the bare-host project root or
    apptainer FATALs on bind sources (verified 2026-06-03 with
    capsule-0201225).

    ``dry_run=True``: render every spec via generate.py but do not POST
    (so the caller can see "would have launched N capsules" without
    side effects on the host listen).

    ``limit``: cap the iteration at the first N capsules (smoke-test
    aid; e.g. ``--limit 1`` for a one-capsule end-to-end).

    Returns a :class:`LaunchOutcome` aggregate. Per-capsule rows are
    always recorded (even on render failure), so the summary is the
    authoritative artifact for any retry pass.
    """
    cohort = get_cohort(cohort_letter)
    capsules = _read_capsule_list(repo_root, cohort.letter)
    if limit is not None and limit >= 0:
        capsules = capsules[:limit]
    caller = caller or os.environ.get("SAC_NAME") or None
    _log = log or (lambda msg: None)
    rows: list[LaunchResult] = []
    n_started = n_rejected = n_error = n_skipped = 0
    for capsule_id in capsules:
        name = _agent_name(cohort.letter, capsule_id)
        try:
            spec = render_spec(
                cohort.letter,
                capsule_id,
                repo_root=repo_root,
                host_repo_root=host_repo_root,
                workdir_example=workdir_example,
                runner=spec_runner,
            )
        except Exception as exc:  # render failed; record + continue
            row = LaunchResult(
                capsule_id=capsule_id,
                agent_name=name,
                status="error",
                error=f"render: {exc}",
            )
            n_error += 1
            rows.append(row)
            _log(f"  [render-error] {capsule_id}: {exc}")
            continue
        if dry_run:
            row = LaunchResult(
                capsule_id=capsule_id,
                agent_name=name,
                status="skipped",
                error="dry-run (POST not sent)",
            )
            n_skipped += 1
            rows.append(row)
            _log(f"  [dry-run] would POST {name}")
            continue
        # Pre-create the workdir bind source on the host before POST.
        # Apptainer FATALs with HTTP 400 kind=bind_unresolvable at the
        # listen's check_spawn stage if the host source doesn't exist
        # (verified 2026-06-03: 48/49 silent-fail batch had missing
        # per-capsule workdirs; the one success had its workdir
        # pre-existing from a prior PR #71-era run). The :ro sources
        # are part of the repo on disk and never need mkdir-ing.
        workdir_host = _extract_workdir_bind(spec)
        if workdir_host is not None:
            workdir_host.mkdir(parents=True, exist_ok=True)
        try:
            http, body = post_spawn(
                name=name,
                caller=caller,
                spec=spec,
                overwrite=False,
                timeout_s=timeout_s,
                opener=spawn_opener,
            )
        except RuntimeError as exc:
            row = LaunchResult(
                capsule_id=capsule_id,
                agent_name=name,
                status="error",
                error=f"transport: {exc}",
            )
            n_error += 1
            rows.append(row)
            _log(f"  [transport-error] {capsule_id}: {exc}")
            continue
        status_label, rc, err = _classify(http, body)
        row = LaunchResult(
            capsule_id=capsule_id,
            agent_name=name,
            status=status_label,
            http_status=http,
            returncode=rc,
            started_at=_dt.datetime.now(_dt.timezone.utc).isoformat(),
            error=err,
        )
        rows.append(row)
        if status_label == "started":
            n_started += 1
            _log(f"  [started] {name}")
        elif status_label == "rejected":
            n_rejected += 1
            _log(f"  [rejected] {name} (rc={rc}): {err}")
        else:
            n_error += 1
            _log(f"  [error] {name} (http={http}): {err}")
    return LaunchOutcome(
        cohort=cohort.letter,
        cohort_slug=cohort.slug,
        n_total=len(rows),
        n_started=n_started,
        n_rejected=n_rejected,
        n_error=n_error,
        n_skipped=n_skipped,
        rows=rows,
    )


def _default_repo_root() -> Path:
    if env := os.environ.get("PAPER_SCITEX_CLEW_ROOT"):
        return Path(env)
    work = Path("/work")
    if work.is_dir():
        return work
    return project_root(__file__)  # marker search; NEVER a parent count


def _build_argparser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="launch_cohort",
        description=(
            "Launch one cohort's capsule fleet by POSTing per-capsule "
            "specs to the host SAC listen (SAC-from-SAC)."
        ),
    )
    p.add_argument("--cohort", required=True,
                   help="Cohort letter (A/B/C).")
    p.add_argument("--repo-root", type=Path, default=None,
                   help="Override the SIF-/local-visible project root the "
                        "launcher ITSELF reads from (capsules.txt, "
                        "generate.py). Default $PAPER_SCITEX_CLEW_ROOT "
                        "or /work. Distinct from --host-repo-root.")
    p.add_argument("--host-repo-root", type=Path, default=None,
                   help="The bare-host project root the emitted specs' "
                        "bind sources will reference (passed through to "
                        "generate.py --host-repo-root). Default "
                        "$PAPER_SCITEX_CLEW_HOST_ROOT env, then "
                        "generate.py falls back to --repo-root. Inside a "
                        "SAC SIF for SAC-from-SAC, set this to the "
                        "bare-host path (e.g. "
                        "`/home/<user>/proj/paper-scitex-clew`); SIF-local "
                        "`/work` will silent-FATAL the child apptainer "
                        "(verified 2026-06-03).")
    p.add_argument("--limit", type=int, default=None,
                   help="Launch only the first N capsules from the "
                        "cohort's capsules.txt (smoke-test aid).")
    p.add_argument("--dry-run", action="store_true",
                   help="Render every spec via generate.py but do not "
                        "POST. Useful for spec-validation passes.")
    p.add_argument("--caller", default=None,
                   help="Override the caller name (default $SAC_NAME).")
    p.add_argument("--timeout", type=float, default=_DEFAULT_TIMEOUT_S,
                   help="Per-capsule POST timeout in seconds (default "
                        f"{_DEFAULT_TIMEOUT_S}).")
    p.add_argument("--out", type=Path, default=None,
                   help="Where to write the run summary JSON (default "
                        "<repo>/runs/cohort_<x>/_launch_summary.json).")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_argparser().parse_args(argv)
    repo_root = args.repo_root or _default_repo_root()
    # host_repo_root: CLI > env > None (let generate.py back-compat to
    # --repo-root). When None, the rendered specs use SIF-local paths
    # for bind sources — which silently FATALs the bare-host apptainer
    # on SAC-from-SAC spawn. We log the resolution so the operator can
    # see at a glance which mode they're in.
    host_repo_root = args.host_repo_root or (
        Path(env) if (env := os.environ.get("PAPER_SCITEX_CLEW_HOST_ROOT"))
        else None
    )
    # workdir_example: env-driven (CLEW_WORKDIR_EXAMPLE). Operator
    # exports this for the scitex arm; plain arm leaves it unset.
    wd_env = os.environ.get("CLEW_WORKDIR_EXAMPLE")
    workdir_example = Path(wd_env) if wd_env else None
    cohort = get_cohort(args.cohort)
    out_path = (
        args.out
        or repo_root / "runs" / f"cohort_{cohort.letter.lower()}" / "_launch_summary.json"
    )
    print(
        f"[launch_cohort] cohort={cohort.letter} repo_root={repo_root} "
        f"host_repo_root={host_repo_root or '(unset → bind sources will use repo_root)'} "
        f"limit={args.limit} dry_run={args.dry_run}",
        file=sys.stderr,
    )
    outcome = launch_cohort(
        cohort_letter=cohort.letter,
        repo_root=repo_root,
        host_repo_root=host_repo_root,
        workdir_example=workdir_example,
        limit=args.limit,
        dry_run=args.dry_run,
        caller=args.caller,
        timeout_s=args.timeout,
        log=lambda msg: print(msg, file=sys.stderr),
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(outcome.to_dict(), indent=2))
    print(
        f"[launch_cohort] wrote {out_path}  "
        f"(total={outcome.n_total} started={outcome.n_started} "
        f"rejected={outcome.n_rejected} error={outcome.n_error} "
        f"skipped={outcome.n_skipped})",
        file=sys.stderr,
    )
    # Exit nonzero if anything went wrong (so CI / wrappers can branch).
    return 0 if outcome.n_error == 0 and outcome.n_rejected == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

# EOF
