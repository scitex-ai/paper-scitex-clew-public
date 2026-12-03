#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""EXP-07: Grouper dedup with Merkle roots (scitex_clew v0.2.5+).

Demonstrates that collapsing repetitive per-patient files into a single
visual DAG node preserves cryptographic verifiability via a Merkle root
over the member hashes.

Design
------
1. Emit N_PATIENTS × N_METRICS files (e.g., P01_alpha.csv, P01_beta.csv,
   P02_alpha.csv, ... — a typical ML-results dump).
2. Apply `pattern_grouper(r"P\\d{2}")`.  Visual nodes drop from
   N_PATIENTS × N_METRICS to N_METRICS groups.
3. Compute Merkle root over each group.  Verify:
     - root_hash changes if ANY member file is modified (tamper detection)
     - root_hash is order-independent
     - every member hash is still stored (no information loss)
4. Render a mermaid DAG snippet showing the collapsed nodes.
"""

import os
import sys
import types

os.environ["JAX_PLATFORMS"] = ""
os.environ["TF_CPP_MIN_LOG_LEVEL"] = "3"
_jc = types.ModuleType("jax._src.clusters")


class _FC:
    pass


_jc.ClusterEnv = _FC
sys.modules["jax._src.clusters"] = _jc

import hashlib
import random

import numpy as np
import pandas as pd

import scitex as stx

from scitex_clew._groupers import FileEntry, pattern_grouper
from scitex_clew._groupers._base import merkle_root

# Repo-root anchor. NEVER count parent directories here -- the depth of this
# file is not a fact about the project, and a count that is right today writes
# to <repo>/scripts/data/ tomorrow while still printing PASS. The rule and the
# incident it comes from are documented in scripts/_shared/_paths.py.
from pathlib import Path  # noqa: E402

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

PROJECT_ROOT = str(project_root(__file__))
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "data", "exp_07_grouper_dedup")

N_PATIENTS = 20
METRICS = ["alpha", "beta", "gamma"]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def write_per_patient_files(workdir):
    """Emit N_PATIENTS × len(METRICS) deterministic CSV files."""
    rng = np.random.default_rng(42)
    entries = []
    for p in range(1, N_PATIENTS + 1):
        for metric in METRICS:
            fname = f"P{p:02d}_{metric}.csv"
            fpath = os.path.join(workdir, fname)
            df = pd.DataFrame(
                {
                    "patient": [f"P{p:02d}"] * 10,
                    "metric": [metric] * 10,
                    "value": rng.standard_normal(10) + p,
                }
            )
            df.to_csv(fpath, index=False)
            entries.append(
                FileEntry(
                    path=fpath,
                    hash=sha256_file(fpath),
                    role="output",
                    session_id="exp_07_session",
                )
            )
    return entries


def render_mermaid(groups_or_entries):
    """Small mermaid snippet for the collapsed DAG."""
    lines = ["graph LR", "  src[Source] --> proc[Processing]"]
    for i, x in enumerate(groups_or_entries):
        nid = f"G{i}"
        if hasattr(x, "members"):  # Group
            lines.append(f'  proc --> {nid}["{x.label}<br/>root={x.root_hash[:8]}..."]')
        else:  # FileEntry
            lines.append(f'  proc --> {nid}["{os.path.basename(x.path)}"]')
    return "\n".join(lines)


@stx.session
def main(
    CONFIG=stx.INJECTED,
    logger=stx.INJECTED,
):
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    workdir = os.path.join(OUTPUT_DIR, "per_patient_files")
    os.makedirs(workdir, exist_ok=True)

    # ------------------------------------------------------------------
    # 1. Generate per-patient files and collect entries
    # ------------------------------------------------------------------
    entries = write_per_patient_files(workdir)
    n_files_before = len(entries)
    print(f"Generated {n_files_before} per-patient files in {workdir}")

    # ------------------------------------------------------------------
    # 2. Apply pattern grouper
    # ------------------------------------------------------------------
    grouper = pattern_grouper(r"P\d{2}")
    grouped = grouper(entries)
    n_nodes_after = len(grouped)

    groups = [g for g in grouped if hasattr(g, "members")]
    singletons = [g for g in grouped if not hasattr(g, "members")]

    print(f"\nAfter pattern_grouper(r'P\\d{{2}}'):")
    print(f"  Input files:         {n_files_before}")
    print(f"  Output DAG nodes:    {n_nodes_after}")
    print(f"    - groups:          {len(groups)}")
    print(f"    - singletons:      {len(singletons)}")
    print(
        f"  Compression ratio:   {n_files_before}→{n_nodes_after} "
        f"({n_files_before / n_nodes_after:.1f}×)"
    )

    for g in groups:
        print(f"    • {g.label}  root={g.root_hash[:16]}...  members={g.size}")

    # ------------------------------------------------------------------
    # 3. Property: order-independent Merkle root
    # ------------------------------------------------------------------
    hashes_original = [m.hash for m in groups[0].members]
    hashes_shuffled = hashes_original.copy()
    random.Random(123).shuffle(hashes_shuffled)
    root_original = merkle_root(hashes_original)
    root_shuffled = merkle_root(hashes_shuffled)
    assert root_original == root_shuffled, "Merkle root order-dependent!"
    print(
        f"\n[Property 1] Order-independent: {root_original == root_shuffled} "
        f"({root_original[:16]}... == shuffled)"
    )

    # ------------------------------------------------------------------
    # 4. Property: tamper detection via group root_hash change
    # ------------------------------------------------------------------
    # Modify one file
    tampered_file = entries[0].path  # P01_alpha.csv
    with open(tampered_file, "a") as f:
        f.write("\n# tampered\n")
    new_hash = sha256_file(tampered_file)
    tampered_entries = [
        FileEntry(
            path=e.path,
            hash=(new_hash if e.path == tampered_file else e.hash),
            role=e.role,
            session_id=e.session_id,
        )
        for e in entries
    ]
    tampered_groups = grouper(tampered_entries)
    tampered_first = [g for g in tampered_groups if hasattr(g, "members")][0]
    root_changed = tampered_first.root_hash != groups[0].root_hash
    print(
        f"[Property 2] Tamper detection: root_hash changed = {root_changed} "
        f"(original {groups[0].root_hash[:12]}... → tampered {tampered_first.root_hash[:12]}...)"
    )

    # ------------------------------------------------------------------
    # 5. Property: no information loss (all member hashes preserved)
    # ------------------------------------------------------------------
    total_member_hashes = sum(g.size for g in groups) + len(singletons)
    no_loss = total_member_hashes == n_files_before
    print(
        f"[Property 3] No information loss: "
        f"{total_member_hashes} member hashes preserved = {no_loss}"
    )

    # ------------------------------------------------------------------
    # 6. Mermaid snippet
    # ------------------------------------------------------------------
    mermaid = render_mermaid(grouped)
    mermaid_path = os.path.join(OUTPUT_DIR, "dedup_dag.mermaid")
    with open(mermaid_path, "w") as f:
        f.write(mermaid)
    print(f"\nMermaid snippet → {mermaid_path}")

    # ------------------------------------------------------------------
    # 7. Summary
    # ------------------------------------------------------------------
    summary = {
        "experiment": "exp_07_grouper_dedup",
        "description": "Merkle-root grouping for DAG visual dedup with preserved verification",
        "n_patients": N_PATIENTS,
        "n_metrics": len(METRICS),
        "n_files_before": n_files_before,
        "n_dag_nodes_after": n_nodes_after,
        "n_groups": len(groups),
        "n_singletons": len(singletons),
        "compression_ratio": round(n_files_before / n_nodes_after, 2),
        "properties": {
            "order_independent_merkle": root_original == root_shuffled,
            "tamper_detected_via_root": root_changed,
            "no_information_loss": no_loss,
            "total_member_hashes": total_member_hashes,
        },
        "groups": [
            {
                "label": g.label,
                "root_hash": g.root_hash,
                "n_members": g.size,
                "member_hashes": [m.hash for m in g.members],
            }
            for g in groups
        ],
        "scitex_clew_version": getattr(
            __import__("scitex_clew"), "__version__", "unknown"
        ),
    }
    stx.io.save(summary, os.path.join(OUTPUT_DIR, "summary.json"))

    all_pass = root_original == root_shuffled and root_changed and no_loss
    print(f"\n{'=' * 60}")
    print(f"EXP-07 VERDICT: {'PASS' if all_pass else 'FAIL'}")
    print(
        f"  compression:    {n_files_before} files → {n_nodes_after} DAG nodes "
        f"({n_files_before / n_nodes_after:.1f}×)"
    )
    print(f"  all 3 Merkle-root properties hold: {all_pass}")
    print(f"{'=' * 60}")

    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())

# EOF
