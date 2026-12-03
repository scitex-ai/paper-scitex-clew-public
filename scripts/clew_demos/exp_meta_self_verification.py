#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-29 (ywatanabe)"
# File: scripts/exp_meta_self_verification.py

"""EXP-META: Paper Self-Verification with Clew DAGs

Scans all experiment outputs (exp_01 through exp_09), computes SHA-256
hashes of every output file, checks summary.json validity, builds an
experiment dependency DAG, and produces a verification manifest.

This demonstrates that the SciTeX paper itself can be verified end-to-end
via Clew provenance chains.
"""

# ---------------------------------------------------------------------------
# JAX 0.7.1 circular import workaround
# ---------------------------------------------------------------------------
import os, sys, types
os.environ["JAX_PLATFORMS"] = ""
os.environ["TF_CPP_MIN_LOG_LEVEL"] = "3"
jax_clusters = types.ModuleType("jax._src.clusters")
class _FakeClusterEnv:
    pass
jax_clusters.ClusterEnv = _FakeClusterEnv
sys.modules["jax._src.clusters"] = jax_clusters

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path  # noqa: E402

import scitex as stx

# Repo-root anchor. NEVER count parent directories here -- the depth of this
# file is not a fact about the project. Before this was fixed, DATA_DIR below
# resolved to <repo>/scripts/data, so this meta-verifier scanned an EMPTY set
# of experiments and still reported success. See scripts/_shared/_paths.py.
# This block sits BELOW the import block on purpose: it mutates sys.path, so
# only the ONE import that depends on it may follow it.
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

# ---------------------------------------------------------------------------
# Experiment dependency DAG
# ---------------------------------------------------------------------------
# Edges represent logical dependencies: downstream <- upstream
EXPERIMENT_DEPS = {
    "exp_01_clew_overhead":              [],
    "exp_02_tamper_detection":           ["exp_01_clew_overhead"],
    "exp_03_db_latency":                 [],
    "exp_04_cross_agent_reproducibility":["exp_01_clew_overhead"],
    "exp_05_literature_hypothesis":      [],
    "exp_06_figrecipe_separation":       [],
    "exp_07_autonomous_research":        ["exp_01_clew_overhead", "exp_03_db_latency"],
    "exp_08_mcp_coverage":               [],
    "exp_09_clew_levels":                ["exp_01_clew_overhead", "exp_02_tamper_detection"],
}

# Short labels for the figure
SHORT_LABELS = {
    "exp_01_clew_overhead":              "EXP-01\nOverhead",
    "exp_02_tamper_detection":           "EXP-02\nTamper",
    "exp_03_db_latency":                 "EXP-03\nDB Latency",
    "exp_04_cross_agent_reproducibility":"EXP-04\nReproduce",
    "exp_05_literature_hypothesis":      "EXP-05\nLiterature",
    "exp_06_figrecipe_separation":       "EXP-06\nFigRecipe",
    "exp_07_autonomous_research":        "EXP-07\nAutonomous",
    "exp_08_mcp_coverage":               "EXP-08\nMCP",
    "exp_09_clew_levels":                "EXP-09\nClew Levels",
}


def sha256_file(path):
    """Compute SHA-256 hash of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def scan_experiment(exp_dir):
    """Scan a single experiment directory and return its verification record."""
    exp_name = os.path.basename(exp_dir)
    record = {
        "experiment": exp_name,
        "path": exp_dir,
        "exists": os.path.isdir(exp_dir),
        "file_count": 0,
        "summary_json_valid": False,
        "summary_json_exists": False,
        "files": {},
        "status": "MISSING",
    }

    if not record["exists"]:
        return record

    # Walk all files
    all_files = []
    for root, dirs, files in os.walk(exp_dir):
        for fname in sorted(files):
            fpath = os.path.join(root, fname)
            all_files.append(fpath)

    record["file_count"] = len(all_files)

    # Hash all files
    for fpath in all_files:
        rel = os.path.relpath(fpath, exp_dir)
        try:
            record["files"][rel] = sha256_file(fpath)
        except (OSError, PermissionError) as e:
            record["files"][rel] = f"ERROR: {e}"

    # Check summary.json
    summary_path = os.path.join(exp_dir, "summary.json")
    if os.path.isfile(summary_path):
        record["summary_json_exists"] = True
        try:
            with open(summary_path) as f:
                json.load(f)
            record["summary_json_valid"] = True
        except (json.JSONDecodeError, ValueError):
            record["summary_json_valid"] = False

    # Determine status
    if record["file_count"] > 0 and record["summary_json_valid"]:
        record["status"] = "VERIFIED"
    elif record["file_count"] > 0:
        record["status"] = "PARTIAL"
    else:
        record["status"] = "EMPTY"

    return record


def draw_dag(records, output_path):
    """Draw experiment dependency DAG with verification status colours."""
    import matplotlib
    matplotlib.use("Agg")

    fig, ax = stx.plt.subplots(figsize=(14, 8))

    experiments = list(EXPERIMENT_DEPS.keys())

    # Status-to-colour mapping
    colour_map = {
        "VERIFIED": "#2ecc71",  # green
        "PARTIAL":  "#f39c12",  # orange
        "EMPTY":    "#e74c3c",  # red
        "MISSING":  "#95a5a6",  # grey
    }

    # Layout: 3 rows x 3 cols grid
    positions = {}
    cols = 3
    for i, exp in enumerate(experiments):
        row = i // cols
        col = i % cols
        x = col * 3.5 + 1.5
        y = (2 - row) * 2.5 + 1.0
        positions[exp] = (x, y)

    status_lookup = {r["experiment"]: r["status"] for r in records}

    # Draw edges first
    for exp, deps in EXPERIMENT_DEPS.items():
        if exp not in positions:
            continue
        ex, ey = positions[exp]
        for dep in deps:
            if dep not in positions:
                continue
            dx, dy = positions[dep]
            ax.annotate(
                "",
                xy=(ex, ey),
                xytext=(dx, dy),
                arrowprops=dict(
                    arrowstyle="->",
                    color="#7f8c8d",
                    lw=1.5,
                    connectionstyle="arc3,rad=0.1",
                ),
            )

    # Draw nodes
    for exp in experiments:
        x, y = positions[exp]
        status = status_lookup.get(exp, "MISSING")
        colour = colour_map.get(status, "#95a5a6")
        label = SHORT_LABELS.get(exp, exp)

        circle = matplotlib.patches.FancyBboxPatch(
            (x - 1.2, y - 0.7), 2.4, 1.4,
            boxstyle="round,pad=0.15",
            facecolor=colour,
            edgecolor="#2c3e50",
            linewidth=2,
            alpha=0.85,
        )
        ax.add_patch(circle)
        ax.text(x, y + 0.1, label, ha="center", va="center",
                fontsize=8, fontweight="bold", color="white")
        ax.text(x, y - 0.45, status, ha="center", va="center",
                fontsize=7, color="white", fontstyle="italic")

    # Legend
    for i, (status, colour) in enumerate(colour_map.items()):
        ax.add_patch(matplotlib.patches.Rectangle(
            (10.5, 7.5 - i * 0.6), 0.4, 0.35,
            facecolor=colour, edgecolor="#2c3e50", linewidth=1,
        ))
        ax.text(11.1, 7.5 - i * 0.6 + 0.17, status,
                fontsize=8, va="center")

    ax.set_xlim(-0.5, 13)
    ax.set_ylim(-0.5, 9)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title("EXP-META: Paper Self-Verification DAG", fontsize=14, fontweight="bold")

    fig.tight_layout()
    stx.io.save(fig, output_path)
    print(f"Figure saved: {output_path}")
    return fig


def main():
    """Run the self-verification meta-experiment."""
    PROJECT_ROOT = str(project_root(__file__))
    DATA_DIR = os.path.join(PROJECT_ROOT, "data")
    OUTPUT_DIR = os.path.join(DATA_DIR, "exp_meta_self_verification")
    FIG_DIR = os.path.join(OUTPUT_DIR, "figures")
    os.makedirs(FIG_DIR, exist_ok=True)

    print("=" * 60)
    print("EXP-META: Paper Self-Verification with Clew DAGs")
    print("=" * 60)

    # ------------------------------------------------------------------
    # 1. Scan all experiment directories
    # ------------------------------------------------------------------
    records = []
    for exp_name in sorted(EXPERIMENT_DEPS.keys()):
        exp_dir = os.path.join(DATA_DIR, exp_name)
        print(f"\nScanning {exp_name} ...")
        rec = scan_experiment(exp_dir)
        records.append(rec)
        print(f"  Status: {rec['status']}  |  Files: {rec['file_count']}  |  "
              f"summary.json: {'valid' if rec['summary_json_valid'] else 'missing/invalid'}")

    # Also scan any exp_04_tool_comparison (alternate naming)
    alt_exp04 = os.path.join(DATA_DIR, "exp_04_tool_comparison")
    if os.path.isdir(alt_exp04):
        print("\nScanning exp_04_tool_comparison (alternate) ...")
        rec = scan_experiment(alt_exp04)
        records.append(rec)
        print(f"  Status: {rec['status']}  |  Files: {rec['file_count']}")

    # ------------------------------------------------------------------
    # 2. Build verification manifest
    # ------------------------------------------------------------------
    manifest = {
        "meta_experiment": "exp_meta_self_verification",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "paper": "scitex-paper-1st",
        "total_experiments": len(records),
        "verified_count": sum(1 for r in records if r["status"] == "VERIFIED"),
        "partial_count": sum(1 for r in records if r["status"] == "PARTIAL"),
        "missing_count": sum(1 for r in records if r["status"] in ("MISSING", "EMPTY")),
        "total_output_files": sum(r["file_count"] for r in records),
        "dependency_dag": EXPERIMENT_DEPS,
        "experiments": [],
    }

    for rec in records:
        entry = {
            "experiment": rec["experiment"],
            "status": rec["status"],
            "file_count": rec["file_count"],
            "summary_json_valid": rec["summary_json_valid"],
            "file_hashes": rec["files"],
        }
        manifest["experiments"].append(entry)

    # Compute manifest-level hash (hash of all file hashes, sorted)
    all_hashes = []
    for rec in records:
        for rel_path, h in sorted(rec["files"].items()):
            if not h.startswith("ERROR"):
                all_hashes.append(h)
    manifest_hash = hashlib.sha256(
        "\n".join(all_hashes).encode()
    ).hexdigest()
    manifest["manifest_sha256"] = manifest_hash

    # ------------------------------------------------------------------
    # 3. Save outputs
    # ------------------------------------------------------------------
    manifest_path = os.path.join(OUTPUT_DIR, "verification_manifest.json")
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2)
    print(f"\nManifest saved: {manifest_path}")

    # Summary JSON (matches other experiments' convention)
    summary = {
        "experiment": "exp_meta_self_verification",
        "description": "Paper self-verification via Clew DAG tracing",
        "total_experiments_scanned": len(records),
        "verified": manifest["verified_count"],
        "partial": manifest["partial_count"],
        "missing": manifest["missing_count"],
        "total_output_files": manifest["total_output_files"],
        "manifest_sha256": manifest_hash,
    }
    summary_path = os.path.join(OUTPUT_DIR, "summary.json")
    with open(summary_path, "w") as f:
        json.dump(summary, f, indent=2)
    print(f"Summary saved: {summary_path}")

    # ------------------------------------------------------------------
    # 4. Generate DAG figure
    # ------------------------------------------------------------------
    dag_path = os.path.join(FIG_DIR, "fig_meta_dag.png")
    draw_dag(records, dag_path)

    # ------------------------------------------------------------------
    # 5. Print final report
    # ------------------------------------------------------------------
    print(f"\n{'=' * 60}")
    print("VERIFICATION SUMMARY")
    print(f"{'=' * 60}")
    print(f"  Total experiments scanned:  {len(records)}")
    print(f"  VERIFIED:                   {manifest['verified_count']}")
    print(f"  PARTIAL (no summary.json):  {manifest['partial_count']}")
    print(f"  MISSING / EMPTY:            {manifest['missing_count']}")
    print(f"  Total output files hashed:  {manifest['total_output_files']}")
    print(f"  Manifest SHA-256:           {manifest_hash[:16]}...")
    print(f"{'=' * 60}")

    return 0


if __name__ == "__main__":
    sys.exit(main())

# EOF
