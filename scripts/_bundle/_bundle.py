"""Top-level bundle orchestrator (Python side).

Invoked by ``scripts/bundle_run.sh`` (and by tests directly via
``run(...)``). Builds the timestamped bundle directory and fills it
with rendered DAGs, raw claims, prompts, score cards, manifest, and
versions fingerprint.

Idempotent: re-running produces a NEW timestamped dir. Read-only at
the source.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Allow direct invocation: ``python scripts/_bundle/_bundle.py ...``
_HERE = Path(__file__).resolve()
_SCRIPTS_DIR = _HERE.parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from _bundle import _capsule, _manifest, _versions  # noqa: E402


REPO_DEFAULT = Path(
    os.environ.get(
        "PAPER_SCITEX_CLEW_ROOT", str(Path.home() / "proj/paper-scitex-clew")
    )
)

DEFAULT_ARMS = ("scitex", "plain")
DEFAULT_RUNS_ROOTS = {
    "A": "/data/scratch/projects/punim0264/ywatanabe/clew_runs/A",
    "B": "/data/scratch/projects/punim0264/ywatanabe/clew_runs/B",
    "C": "/data/scratch/projects/punim0264/ywatanabe/clew_runs/C",
}


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _resolve_runs_root(cohort: str, override: str | None) -> Path:
    if override:
        return Path(override)
    env_key = f"CLEW_RUNS_ROOT_{cohort}"
    env = os.environ.get(env_key)
    if env:
        return Path(env)
    return Path(DEFAULT_RUNS_ROOTS[cohort])


def _default_out_for(cohort: str, repo: Path, stamp: str) -> Path:
    return repo / "runs" / f"cohort_{cohort.lower()}" / "_bundles" / stamp


def _discover_capsules(runs_root: Path, arms: list[str]) -> list[str]:
    """Union of capsule dirs across the named arms.

    Mirrors the scorer's discovery so the bundle covers the same set
    the operator looks at. Excludes dotfiles and ``_*`` scratch dirs.
    """
    found: set[str] = set()
    for arm in arms:
        arm_root = runs_root / arm
        if not arm_root.is_dir():
            continue
        for entry in sorted(arm_root.iterdir()):
            if not entry.is_dir():
                continue
            n = entry.name
            if n.startswith(".") or n.startswith("_"):
                continue
            found.add(n)
    return sorted(found)


def _maybe_run_scorer(
    repo: Path,
    cohort: str,
    runs_root: Path,
    arms: list[str],
    out_dir: Path,
    *,
    skip: bool = False,
) -> dict[str, Any] | None:
    """Best-effort: run ``scripts/calc_score.py`` and capture json+txt.

    The scorer may not be importable for every cohort+arm combo (e.g.
    oracles missing in a tmpdir test). On any failure we just record
    the error in the bundle's ``arm_compare.txt`` and return None.
    """
    arm_compare_json = out_dir / "arm_compare.json"
    arm_compare_txt = out_dir / "arm_compare.txt"
    if skip:
        arm_compare_txt.write_text("scorer skipped (--no-score)\n")
        return None
    calc = repo / "scripts" / "calc_score.py"
    if not calc.exists():
        arm_compare_txt.write_text(f"scorer not found at {calc}\n")
        return None
    cmd = [
        sys.executable,
        str(calc),
        "--cohort",
        cohort,
        "--runs-root",
        str(runs_root),
        "--arms",
        *arms,
        "--auto-discover",
        "--out",
        str(arm_compare_json),
    ]
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired) as exc:
        arm_compare_txt.write_text(
            f"scorer invocation failed: {exc!r}\ncmd: {' '.join(cmd)}\n"
        )
        return None
    txt = res.stdout or ""
    if res.stderr:
        txt += "\n---stderr---\n" + res.stderr
    arm_compare_txt.write_text(txt)
    if arm_compare_json.exists():
        try:
            return json.loads(arm_compare_json.read_text())
        except Exception:
            return None
    return None


def _copy_template_assets(repo: Path, out_dir: Path) -> dict[str, str]:
    """Copy ``prompt.tmpl`` and the cohort eval adapter into the bundle.

    Both are cohort-agnostic and live under
    ``scripts/cohorts/_shared/``. The translation METHOD is no longer a
    bundled per-project prompt — it is the auto-loaded ``scitexification``
    skill (see CLEW_EVAL_ADAPTER.md). We bundle only the cohort eval
    contract (``CLEW_EVAL_ADAPTER.md``) for offline review. If a file is
    missing (e.g. repo reorg), we leave a stub note - the bundle should
    never crash on asset copying.
    """
    out: dict[str, str] = {}
    pt_src = repo / "scripts" / "cohorts" / "_shared" / "prompt.tmpl"
    tt_src = (
        repo / "scripts" / "cohorts" / "_shared" / "prompts" / "CLEW_EVAL_ADAPTER.md"
    )
    if pt_src.exists():
        try:
            shutil.copy2(pt_src, out_dir / "prompt.tmpl")
            out["prompt.tmpl"] = str(pt_src)
        except OSError as exc:
            (out_dir / "prompt.tmpl").write_text(f"# copy failed: {exc!r}\n")
            out["prompt.tmpl"] = f"copy_failed:{exc!r}"
    else:
        (out_dir / "prompt.tmpl").write_text(f"# source not found: {pt_src}\n")
        out["prompt.tmpl"] = "missing"
    if tt_src.exists():
        try:
            shutil.copy2(tt_src, out_dir / "clew_eval_adapter.md")
            out["clew_eval_adapter.md"] = str(tt_src)
        except OSError as exc:
            (out_dir / "clew_eval_adapter.md").write_text(f"# copy failed: {exc!r}\n")
            out["clew_eval_adapter.md"] = f"copy_failed:{exc!r}"
    else:
        (out_dir / "clew_eval_adapter.md").write_text(f"# source not found: {tt_src}\n")
        out["clew_eval_adapter.md"] = "missing"
    return out


def _write_readme(
    out_dir: Path,
    *,
    cohort: str,
    runs_root: Path,
    arms: list[str],
    capsules: list[str],
    versions: dict,
    asset_sources: dict[str, str],
) -> Path:
    """Write the per-bundle README.md describing what's in the bundle."""
    lines = [
        f"# Bundle: cohort {cohort}",
        "",
        f"- UTC: {datetime.now(timezone.utc).isoformat()}",
        f"- runs_root: `{runs_root}`",
        f"- arms: {arms}",
        f"- capsules: {len(capsules)}",
        f"- model: `{versions.get('model')}`",
        f"- claude CLI: `{versions.get('claude_cli')}`",
        f"- scitex pkg: `{(versions.get('packages') or {}).get('scitex')}`",
        f"- scitex_clew: `{(versions.get('packages') or {}).get('scitex_clew')}`",
        f"- git rev: `{(versions.get('git') or {}).get('rev')}`",
        "",
        "## Contents",
        "- `arm_compare.json` / `arm_compare.txt`: scorer output (copy).",
        "- `manifest.json`: file listing + sha256s.",
        "- `versions.json`: full versions/environment fingerprint.",
        "- `prompt.tmpl`, `clew_eval_adapter.md`: cohort-agnostic prompt assets.",
        "- `per_capsule/<capsule>/`: per-capsule artefacts:",
        "  - `claims.json` (or `NOT_FOUND.txt`)",
        "  - `PROMPT.md` (what the agent saw)",
        "  - `solver_summary.json` (n_turns, tool calls, exit code)",
        "  - `solver_tail.jsonl` (last 50 stream-json events)",
        "  - `scripts_tree.txt` (if the agent emitted scripts/)",
        "  - `dag.svg` / `dag.png` (rendered if clew DB present)",
        "  - `dag_status.txt` (rendered | no_clew_db | render_failed)",
        "  - `provenance_summary.json` (per-claim chain lookup or no_db)",
        "  - `score_card.json` (per-claim PASS/FAIL/PENDING + ideal)",
        "- `per_capsule/_missing/`: per-capsule status files for capsules with no claims.json at all.",
        "",
        "## Asset sources",
    ]
    for k, v in asset_sources.items():
        lines.append(f"- `{k}` <- `{v}`")
    p = out_dir / "README.md"
    p.write_text("\n".join(lines) + "\n")
    return p


def run(
    cohort: str,
    runs_root: Path,
    *,
    arms: list[str] | None = None,
    out_dir: Path | None = None,
    repo: Path | None = None,
    capsules: list[str] | None = None,
    skip_scorer: bool = False,
) -> Path:
    """Build the bundle. Returns the bundle root path."""
    cohort = cohort.upper()
    if cohort not in {"A", "B", "C"}:
        raise ValueError(f"cohort must be A, B or C; got {cohort!r}")
    arms = list(arms) if arms else list(DEFAULT_ARMS)
    repo = repo or REPO_DEFAULT
    stamp = _utc_stamp()
    out_dir = out_dir or _default_out_for(cohort, repo, stamp)
    out_dir.mkdir(parents=True, exist_ok=True)
    per_cap_dir = out_dir / "per_capsule"
    per_cap_dir.mkdir(parents=True, exist_ok=True)

    # 1. Cohort-agnostic asset copies.
    asset_sources = _copy_template_assets(repo, out_dir)

    # 2. Versions fingerprint.
    versions = _versions.write_versions_json(out_dir / "versions.json", repo=repo)

    # 3. Scorer (best-effort).
    arm_compare = _maybe_run_scorer(
        repo, cohort, runs_root, arms, out_dir, skip=skip_scorer
    )

    # 4. Capsule discovery.
    if capsules is None:
        capsules = _discover_capsules(runs_root, arms)

    # 5. Per-capsule artefacts.
    for cap in capsules:
        # The bundle prefers the FIRST arm that has claims.json present;
        # if none have it, we record under _missing/.
        chosen_arm = None
        for arm in arms:
            if (runs_root / arm / cap / _capsule.CLAIMS_REL).exists():
                chosen_arm = arm
                break
        if chosen_arm is None:
            # Still collect any prompt + solver log under the first arm
            # that has the capsule dir at all.
            for arm in arms:
                if (runs_root / arm / cap).is_dir():
                    chosen_arm = arm
                    break
        if chosen_arm is None:
            _capsule.record_missing(per_cap_dir, cap, "(none)", "capsule dir absent")
            continue
        _capsule.collect_capsule(
            runs_root,
            chosen_arm,
            cap,
            per_cap_dir,
            arm_compare=arm_compare,
        )
        # If THIS arm had no claims, also record missing.
        if not (runs_root / chosen_arm / cap / _capsule.CLAIMS_REL).exists():
            _capsule.record_missing(per_cap_dir, cap, chosen_arm, "claims.json absent")

    # 6. README.
    _write_readme(
        out_dir,
        cohort=cohort,
        runs_root=runs_root,
        arms=arms,
        capsules=capsules,
        versions=versions,
        asset_sources=asset_sources,
    )

    # 7. Manifest LAST so it sees every other file.
    _manifest.write_manifest(out_dir)

    return out_dir


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="bundle_run")
    p.add_argument("--cohort", required=True, choices=["A", "B", "C"])
    p.add_argument("--runs-root")
    p.add_argument("--arms", nargs="+", default=list(DEFAULT_ARMS))
    p.add_argument("--out")
    p.add_argument("--repo", default=str(REPO_DEFAULT))
    p.add_argument(
        "--capsules",
        help="Newline- or comma-delimited capsule list to limit "
        "the bundle (otherwise auto-discover).",
    )
    p.add_argument(
        "--no-score",
        action="store_true",
        help="Skip running scripts/calc_score.py; arm_compare.txt will contain a stub.",
    )
    return p


def _parse_capsule_arg(arg: str | None) -> list[str] | None:
    if not arg:
        return None
    s = arg.strip()
    # If it's a path, read the file; else split on comma/newline.
    if "\n" not in s and "," not in s and Path(s).is_file():
        text = Path(s).read_text()
        return [
            l.strip() for l in text.splitlines() if l.strip() and not l.startswith("#")
        ]
    sep = "," if "," in s else "\n"
    return [l.strip() for l in s.split(sep) if l.strip()]


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    cohort = args.cohort.upper()
    runs_root = _resolve_runs_root(cohort, args.runs_root)
    repo = Path(args.repo)
    out = Path(args.out) if args.out else None
    capsules = _parse_capsule_arg(args.capsules)
    bundle = run(
        cohort,
        runs_root,
        arms=args.arms,
        out_dir=out,
        repo=repo,
        capsules=capsules,
        skip_scorer=args.no_score,
    )
    # The bash driver greps for this token to surface the path.
    print(f"BUNDLE_DIR={bundle}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
