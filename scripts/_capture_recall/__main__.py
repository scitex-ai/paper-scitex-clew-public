"""CLI: trace commands (or read existing strace logs), read Clew's records, score.

    python -m scripts._capture_recall \\
        --project PROJECT --cmd "python scripts/01.py" [--cmd ...] \\
        --out report.json [--dsn DSN] [--log-dir DIR] [--ignore PATTERN ...]

    # a log recorded elsewhere, e.g. by the containerised runner, where the
    # project was mounted at /work/project:
    python -m scripts._capture_recall \\
        --project HOST_SNAPSHOT --strace-log strace.log [--strace-log ...] \\
        --path-map /work/project=HOST_SNAPSHOT --out report.json --dsn DSN

With ``--cmd`` the Clew sessions scored are those the commands created; with
``--strace-log`` they are every session of the project's Clew scope (a run
store holds one run), or only those named by ``--session``. ``--path-map``
rewrites recorded-side prefixes, in the logs and in the store alike, before
comparison; the parsing rules are otherwise identical.

Writes ``report.json`` and ``report.md``; prints the markdown on stdout and
diagnostics on stderr. Exit status is nonzero when a traced command fails.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import logging
import re
import subprocess
import sys
from importlib import metadata
from pathlib import Path

from ._clew import clew_records, list_session_ids, project_scope
from ._compare import compare, to_markdown
from ._pathmap import parse_path_map
from ._strace import TRACED_SYSCALLS, parse_strace_detailed, trace_run
from scripts._shared._subenv import child_env

log = logging.getLogger("capture_recall")

_PKGS = ("scitex", "scitex-clew", "scitex-io", "scitex-session", "scitex-dev")


def _versions() -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for p in _PKGS:
        try:
            out[p] = metadata.version(p)
        except metadata.PackageNotFoundError:
            out[p] = None
    return out


def _strace_version(strace: str) -> str:
    res = subprocess.run(
        [strace, "-V"], capture_output=True, text=True, check=True, env=child_env()
    )
    return res.stdout.splitlines()[0].strip()


def _redact(dsn: str | None) -> str | None:
    return re.sub(r"(password=)[^&]+|(:)[^:@/]+(@)", r"\1\2***\3", dsn) if dsn else dsn


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m scripts._capture_recall")
    p.add_argument("--project", required=True, help="measured project root")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--cmd", action="append", help="command to trace (repeatable)")
    src.add_argument(
        "--strace-log",
        action="append",
        help="existing `strace -f -y` log to score instead of tracing (repeatable)",
    )
    p.add_argument(
        "--path-map",
        action="append",
        default=[],
        metavar="RECORDED_PREFIX=HOST_PREFIX",
        help="read recorded paths under RECORDED_PREFIX as HOST_PREFIX (repeatable)",
    )
    p.add_argument(
        "--session",
        action="append",
        help="with --strace-log: Clew session ids to score (default: all in scope)",
    )
    p.add_argument("--cwd", help="working dir for the commands (default: --project)")
    p.add_argument(
        "--out", required=True, help="report JSON path (markdown written next to it)"
    )
    p.add_argument("--dsn", help="Clew store DSN (default: $SCITEX_STORE_DSN)")
    p.add_argument(
        "--log-dir", help="where strace logs go (default: <out stem>_strace/)"
    )
    p.add_argument(
        "--ignore", action="append", default=[], help="extra fnmatch exclusion"
    )
    p.add_argument("--strace", default="strace")
    return p


def _trace_commands(args, cwd: Path, out: Path):
    """Run each ``--cmd`` under strace; yield (log path, exit status)."""
    log_dir = (
        Path(args.log_dir).resolve()
        if args.log_dir
        else out.with_name(out.stem + "_strace")
    )
    for i, cmd in enumerate(args.cmd):
        lp = log_dir / f"{i:02d}.strace"
        log.info("tracing %r -> %s", cmd, lp)
        # the traced command's own output goes beside its log, keeping our
        # stdout for the formatted result only
        lp.parent.mkdir(parents=True, exist_ok=True)
        rc = 0
        try:
            with open(lp.with_suffix(".out"), "w") as fh:
                trace_run(
                    cmd,
                    cwd,
                    lp,
                    strace=args.strace,
                    stdout=fh,
                    stderr=subprocess.STDOUT,
                )
        except subprocess.CalledProcessError as exc:
            log.error("traced command failed (exit %s): %r", exc.returncode, cmd)
            rc = exc.returncode or 1
        yield lp, rc


def run(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.session and not args.strace_log:
        parser.error("--session applies only with --strace-log")
    try:
        path_map = parse_path_map(args.path_map)
    except ValueError as exc:
        parser.error(str(exc))
    project = Path(args.project).resolve()
    cwd = Path(args.cwd).resolve() if args.cwd else project
    out = Path(args.out).resolve()

    truth: dict = {}
    excluded: dict = {}
    logs: list[str] = []
    rc = 0
    if args.cmd:
        before = list_session_ids(args.dsn, cwd)
        sources = _trace_commands(args, cwd, out)
    else:
        sources = ((Path(lp).resolve(), 0) for lp in args.strace_log)
    for lp, status in sources:
        rc = rc or status
        logs.append(str(lp))
        units, exc_items = parse_strace_detailed(
            lp, project, ignore=args.ignore, cwd=cwd, path_map=path_map
        )
        for u, items in units.items():
            truth.setdefault(u, set()).update(items)
        excluded.update(exc_items)
    if args.cmd:
        sessions = sorted(list_session_ids(args.dsn, cwd) - before)
        log.info("new Clew sessions: %s", sessions)
    else:
        sessions = sorted(args.session or list_session_ids(args.dsn, cwd))
        log.info("Clew sessions in scope: %s", sessions)
    recorded = clew_records(sessions, dsn=args.dsn, cwd=cwd, path_map=path_map)

    report = compare(truth, recorded, excluded=excluded, project_root=str(project))
    report["meta"] = {
        "measured_at": _dt.datetime.now(_dt.UTC).isoformat(),
        "project": str(project),
        "cwd": str(cwd),
        "commands": args.cmd,
        "strace_logs": logs,
        "strace_log_source": "traced" if args.cmd else "external",
        "path_map": [list(p) for p in path_map],
        # an external log's tracer is not ours to know; its producer records
        # it (e.g. the runner's result.json)
        "strace": _strace_version(args.strace) if args.cmd else None,
        "traced_syscalls": list(TRACED_SYSCALLS),
        "extra_ignore": args.ignore,
        "clew_project_scope": project_scope(cwd),
        "clew_sessions": sessions,
        "store_dsn": _redact(args.dsn),
        "instrument_env_versions": _versions(),
        "python": sys.version.split()[0],
        "traced_exit_status": rc,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    # Plain writes on purpose: the instrument must not record itself into
    # the Clew store it is measuring (stx.io would).
    text = json.dumps(report, indent=2, sort_keys=True)  # stx-allow: STX-IO006
    out.write_text(text + "\n")
    md = to_markdown(report)
    out.with_suffix(".md").write_text(md)
    sys.stdout.write(md)
    log.info("wrote %s and %s", out, out.with_suffix(".md"))
    return rc


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, stream=sys.stderr, format="%(levelname)s %(message)s"
    )
    sys.exit(run())


if __name__ == "__main__":
    main()
