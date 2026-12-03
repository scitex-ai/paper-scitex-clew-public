#!/usr/bin/env python3
"""Post-step DAG figure renderer for cohort capsule runs.

Runs after `spartan_one_capsule.sh` returns rc=0 (capsule completed,
submission.json written). Reads the per-capsule Clew sqlite DB and
renders the DAG to `submission/dag.svg` (+ `.png` when the
underlying renderer supports it). Always writes
`submission/dag_status.txt` describing what happened so the
operator can audit each capsule by directory listing alone — the
status file is the contract for "I tried, here is the result".

Operator request: msg 1034 row 685 ("submission側にDAG画像を入れる
件 [...] 私がディレクトリ見ながら画像も見れると思うので"). Lead
approved candidate (ii) host-side post-step in a2a 4899b3aa.

# Why host-side, not solver-side

(i) solver-side rendering would need libgthread + scitex-io full-mode
inside sac-base.sif, blocking on agent-container PR #322. (ii)
host-side runs against the persisted sqlite after the capsule exits,
independent of the solver's minimal-vs-full-mode path, ships sooner.

# Behaviour contract

- Always exits 0 (the wrapper must NOT fail on render failure — the
  capsule's submission.json + claims are the load-bearing artefacts;
  the figure is an operator convenience).
- Always writes `dag_status.txt` with one of:
    - `rendered`         — dag.svg (+ optional .png) present, > 0 bytes
    - `render_failed`    — renderer raised; details in the message
    - `no_clew_module`   — scitex_clew not importable in this env
    - `no_db`            — DB file missing under the capsule run dir
- DB search order (first existing wins):
    - <capsule-run-dir>/.scitex/clew/runtime/clew.db   — canonical
      (fleet `.scitex/<pkg>/runtime/<pkg>.db` convention; scitex-clew
      0.10+ writes this name and auto-migrates db.sqlite on open)
    - <capsule-run-dir>/.scitex/clew/runtime/db.sqlite — legacy name
    - <capsule-run-dir>/.scitex/clew/clew.db           — legacy flat
    - <capsule-run-dir>/.scitex/clew/db.sqlite         — legacy flat
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any


def find_clew_db(capsule_rundir: Path) -> Path | None:
    """Locate the per-capsule Clew sqlite.

    Tries (in order):
      1. capsule_rundir/.scitex/clew/runtime/clew.db    — canonical name
      2. capsule_rundir/.scitex/clew/runtime/db.sqlite  — legacy name
      3. capsule_rundir/.scitex/clew/clew.db            — legacy flat layout
      4. capsule_rundir/.scitex/clew/db.sqlite          — legacy flat layout

    `clew.db` first: scitex-clew ≥0.10 writes the fleet-canonical
    `.scitex/clew/runtime/clew.db` and only auto-migrates a legacy
    `db.sqlite` when IT opens the store — a host-side reader that only
    knows `db.sqlite` reports a false `no_db` (job 27068827 evidence:
    clew.db present, dag_status said no_db).
    """
    candidates = [
        capsule_rundir / ".scitex" / "clew" / "runtime" / "clew.db",
        capsule_rundir / ".scitex" / "clew" / "runtime" / "db.sqlite",
        capsule_rundir / ".scitex" / "clew" / "clew.db",
        capsule_rundir / ".scitex" / "clew" / "db.sqlite",
    ]
    for cand in candidates:
        if cand.is_file() and cand.stat().st_size > 0:
            return cand
    return None


def render_dag_to_dir(
    db_path: Path,
    out_dir: Path,
    *,
    basename: str = "dag",
) -> dict[str, Any]:
    """Render the DAG into out_dir; return a status dict.

    Tries known scitex_clew render entry points in order so we don't
    pin a specific version:
      - scitex_clew.render_dag(db, out)
      - scitex_clew.to_svg(db, out)
      - scitex_clew.graph_to_svg(db, out)

    Returns a dict with keys:
      - status: 'rendered' | 'render_failed' | 'no_clew_module'
      - message: explanation string
      - artefacts: list of basenames written under out_dir

    Never raises — captures every exception into the status dict.
    """
    artefacts: list[str] = []
    try:
        import scitex_clew  # noqa: F401
    except Exception as exc:
        return {
            "status": "no_clew_module",
            "message": f"scitex_clew not importable: {exc!r}",
            "artefacts": artefacts,
        }

    renderers: list[tuple[str, Any]] = []
    for name in ("render_dag", "to_svg", "graph_to_svg"):
        fn = getattr(scitex_clew, name, None)
        if callable(fn):
            renderers.append((name, fn))
    if not renderers:
        return {
            "status": "render_failed",
            "message": (
                "no known render entry point on scitex_clew "
                "(tried: render_dag, to_svg, graph_to_svg)"
            ),
            "artefacts": artefacts,
        }

    out_dir.mkdir(parents=True, exist_ok=True)
    svg_out = out_dir / f"{basename}.svg"
    png_out = out_dir / f"{basename}.png"
    last_err: Exception | None = None

    # scitex_clew.render_dag(output_path, claims=True, db_path=<store>) —
    # output format inferred from the OUTPUT suffix; the store is read from
    # the EXPLICIT db_path (scitex-clew 0.7.0, 2026-07-03). Passing db_path
    # is what fixes the earlier "returned without writing" symptom: the
    # host-side caller runs with cwd=repo-root, so clew's default cwd-walk
    # store resolution found nothing and built an empty DAG. The explicit
    # db_path routes it at the capsule's own ledger (db_path is resolved by
    # find_clew_db: canonical runtime/clew.db preferred, legacy db.sqlite
    # fallbacks).
    # In 0.7.0 a missing store raises FileNotFoundError and an empty view
    # raises ValueError, so a real problem now surfaces as a clear error
    # instead of a silent no-write.
    def _invoke(fn: Any, out_path: Path) -> Exception | None:
        try:
            fn(str(out_path), claims=True, db_path=str(db_path))
            return None
        except TypeError:
            # Fallbacks for older scitex_clew floors (drop once 0.7.0+ is
            # pinned everywhere): first the no-db_path kwarg form (0.2.22),
            # then the legacy positional (db_path, out_path).
            try:
                fn(str(out_path), claims=True)
                return None
            except TypeError:
                try:
                    fn(str(db_path), str(out_path))
                    return None
                except Exception as exc3:
                    return exc3
            except Exception as exc2:
                return exc2
        except Exception as exc:
            return exc

    for name, fn in renderers:
        err = _invoke(fn, svg_out)
        if err is not None:
            last_err = err
            continue
        if not (svg_out.exists() and svg_out.stat().st_size > 0):
            last_err = RuntimeError(
                f"scitex_clew.{name} returned without writing {svg_out}"
            )
            continue
        artefacts.append(svg_out.name)
        # Optional PNG via the same fn; best-effort.
        _png_err = _invoke(fn, png_out)
        if _png_err is None and png_out.exists() and png_out.stat().st_size > 0:
            artefacts.append(png_out.name)
        return {
            "status": "rendered",
            "message": f"rendered via scitex_clew.{name}",
            "artefacts": artefacts,
        }

    return {
        "status": "render_failed",
        "message": f"all renderers failed; last error: {last_err!r}",
        "artefacts": artefacts,
    }


def write_status(out_dir: Path, status: str, message: str = "") -> Path:
    """Write a human-readable dag_status.txt next to the artefacts."""
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "dag_status.txt"
    body = f"{status}\n{message}\n" if message else f"{status}\n"
    p.write_text(body)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="render_dag",
        description=(
            "Render the per-capsule Clew DAG into the submission/ "
            "directory as a post-step after sac success."
        ),
    )
    parser.add_argument(
        "--capsule-rundir",
        type=Path,
        required=True,
        help=(
            "The capsule's writable run directory (the workdir bind "
            "source) — typically "
            "$CLEW_RUNS_SCRATCH/cohort_<x>_<arm>/<capsule_id>. "
            "Used to locate .scitex/clew/runtime/clew.db "
            "(legacy db.sqlite names also accepted)."
        ),
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        required=True,
        help=(
            "Directory to write dag.svg / dag.png / dag_status.txt "
            "into. Typically <capsule-rundir>/submission so the "
            "operator sees the figure alongside submission.json."
        ),
    )
    parser.add_argument(
        "--basename",
        default="dag",
        help=(
            "Output basename (default: 'dag' -> dag.svg / dag.png). "
            "Override if you want to render multiple variants into "
            "the same dir."
        ),
    )
    args = parser.parse_args(argv)

    db = find_clew_db(args.capsule_rundir)
    if db is None:
        write_status(
            args.out_dir,
            "no_db",
            (
                f"no clew DB found under {args.capsule_rundir} "
                f"(tried .scitex/clew/runtime/{{clew.db,db.sqlite}} "
                f"and legacy .scitex/clew/{{clew.db,db.sqlite}})"
            ),
        )
        # Non-fatal — the capsule may have used minimal-mode (no Clew
        # registration). Exit 0 so the wrapper doesn't choke on it.
        return 0

    result = render_dag_to_dir(db, args.out_dir, basename=args.basename)
    write_status(args.out_dir, result["status"], result["message"])
    # Mirror to stdout/stderr so the SLURM log captures the result
    # without requiring the operator to cat the status file.
    print(
        f"[render_dag] {result['status']}: {result['message']}; "
        f"artefacts={result['artefacts']}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

# EOF
