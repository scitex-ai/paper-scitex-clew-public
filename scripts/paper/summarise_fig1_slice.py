#!/usr/bin/env python3
"""Fig. 1 evidence: the running example's slice and the material it replaces.

DEVELOPMENT values. The running example is the claim named by
``CONFIG.FIG1.FIG1.CLAIM_ID`` (``e3_reached_correct``), registered by
``scripts/register_claims.py --only paper_e3_faults_states`` with a row/column
locator into ``data/paper_e3_faults/e3_claim_states.csv``.

Reads, through the clew Python API (the store named by ``SCITEX_STORE_DSN``):

* ``scitex_clew.slice(<claim>, level=L).to_dict()`` for L = 0, 1, 2;
* ``compare_levels([<claim>])`` -> runs / files / nodes / edges per level;

and, without opening a file, the size of the archived E3 run directory that
the slice replaces (``CONFIG.DEV_RUNS.DEV_RUNS.E3_FAULTS``: regular files and
their bytes from ``os.scandir`` / ``stat``; symbolic links are not followed
and not counted).

Writes into ``data/paper_fig1/``

* ``slice_l1.json``: the level-1 slice (``ProvenanceSlice.to_dict()``), with
  in-project paths made relative to the project root, plus ``run_scripts``
  (run id -> recorded script);
* ``slice_counts.csv``: one row per material (archived run directory, slice
  level 0/1/2): runs, files, nodes, edges, bytes, megabytes, and the slice's
  files by kind (code, config, data, external). The ``slice_example_*``
  claims are minted from it (scripts/_register_claims/_specs_fig1.py).

The figure is drawn from these two files by plot_fig1_running_example.py, in
a separate session, so the claims' lineage is this small run alone.
"""

import os
import sys
from pathlib import Path

import pandas as pd
import scitex as stx
import scitex_clew

# compare_levels is not exported at the top level in clew 0.34.0; this is the
# path the scitex-clew skill (06_minimal-slice-and-claim-values) documents.
from scitex_clew._chain._slice import compare_levels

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

from _shared._paths import project_root

PROJECT_ROOT = str(project_root(__file__))
EVIDENCE_DIR = os.path.join(PROJECT_ROOT, "data", "paper_fig1")

RAW = "archived run directory"
LEVEL_ROW = {0: "slice level 0", 1: "slice level 1", 2: "slice level 2"}
KINDS = ("code", "config", "data", "external")


# ---------------------------------------------------------------- measuring
def walk_size(root):
    """(regular files, bytes) under ``root`` from directory entries only.

    ``os.scandir`` + ``DirEntry.stat`` never open a file, so the count costs
    no reads and the session records none. Links are not followed."""
    n_files = n_bytes = 0
    stack = [root]
    while stack:
        with os.scandir(stack.pop()) as it:
            for entry in it:
                if entry.is_dir(follow_symlinks=False):
                    stack.append(entry.path)
                elif entry.is_file(follow_symlinks=False):
                    n_files += 1
                    n_bytes += entry.stat(follow_symlinks=False).st_size
    if n_files == 0:
        raise RuntimeError(f"no files under {root}: wrong run directory?")
    return n_files, n_bytes


def file_kind(path, external, root=PROJECT_ROOT):
    """code / config / data / external, from the path only."""
    if external:
        return "external"
    rel = os.path.relpath(path, root) if os.path.isabs(path) else path
    if rel.endswith(".py"):
        return "code"
    if rel.startswith("config" + os.sep):
        return "config"
    return "data"


def slice_bytes(sl_dict):
    """Bytes of every file of the slice, from ``stat`` (no read)."""
    return sum(os.stat(f["path"]).st_size for f in sl_dict["files"])


def kind_counts(sl_dict):
    out = dict.fromkeys(KINDS, 0)
    for f in sl_dict["files"]:
        out[file_kind(f["path"], f["external"])] += 1
    return out


def counts_table(levels, slices, raw_files, raw_bytes):
    """One row per material; the archived directory has no runs/graph."""
    rows = [
        {
            "material": RAW,
            "level": pd.NA,
            "runs": pd.NA,
            "files": raw_files,
            "nodes": pd.NA,
            "edges": pd.NA,
            "bytes": raw_bytes,
            **dict.fromkeys(KINDS, pd.NA),
        }
    ]
    for lvl in sorted(levels):
        rows.append(
            {
                "material": LEVEL_ROW[lvl],
                "level": lvl,
                **levels[lvl],
                "bytes": slice_bytes(slices[lvl]),
                **kind_counts(slices[lvl]),
            }
        )
    df = pd.DataFrame(rows)
    df["megabytes"] = (df["bytes"] / 1e6).round(1)
    int_cols = ["level", "runs", "files", "nodes", "edges", "bytes", *KINDS]
    df[int_cols] = df[int_cols].astype("Int64")
    cols = [
        "material",
        "level",
        "runs",
        "files",
        "nodes",
        "edges",
        "bytes",
        "megabytes",
    ]
    return df[cols + list(KINDS)]


def relativize(obj, root=PROJECT_ROOT):
    """Every in-project absolute path in ``obj`` -> project-relative.

    The root itself becomes ``"."`` (clew >= 0.37 records each kept run's
    project root in the slice's ``scripts``), so the committed slice is the
    same in every checkout.
    """
    base = root.rstrip(os.sep)
    prefix = base + os.sep
    if isinstance(obj, str):
        return "." if obj == base else obj.replace(prefix, "")
    if isinstance(obj, list):
        return [relativize(x, root) for x in obj]
    if isinstance(obj, dict):
        return {relativize(k, root): relativize(v, root) for k, v in obj.items()}
    return obj


@stx.session
def main(
    CONFIG=stx.session.INJECTED,
    plt=stx.session.INJECTED,
    COLORS=stx.session.INJECTED,
    rngg=stx.session.INJECTED,
    logger=stx.session.INJECTED,
):
    """Slice the running-example claim and measure the material it replaces."""
    claim_id = str(CONFIG.FIG1.FIG1.CLAIM_ID)
    run_dir = str(CONFIG.DEV_RUNS.DEV_RUNS.E3_FAULTS)

    levels = compare_levels([claim_id])
    slices = {lvl: scitex_clew.slice(claim_id, level=lvl).to_dict() for lvl in levels}
    sl1 = slices[1]
    if len(sl1["runs"]) != 1:
        raise RuntimeError(f"expected a one-run slice for {claim_id}: {sl1['runs']}")
    raw_files, raw_bytes = walk_size(run_dir)
    df = counts_table(levels, slices, raw_files, raw_bytes)

    db = scitex_clew.get_db()
    sl1["run_scripts"] = {sid: db.get_run(sid)["script_path"] for sid in sl1["runs"]}
    stx.io.save(relativize(sl1), os.path.join(EVIDENCE_DIR, "slice_l1.json"))
    stx.io.save(df, os.path.join(EVIDENCE_DIR, "slice_counts.csv"), index=False)
    logger.info(
        f"{claim_id}: level 1 = {levels[1]}; archived run directory "
        f"{raw_files} files, {raw_bytes / 1e6:.1f} MB"
    )
    return 0


if __name__ == "__main__":
    # Refuse the fleet store before anything opens one (rule 3c): clew
    # resolves an unset SCITEX_STORE_DSN to fleet-store-host:55432.
    from _store._guard import UnsafeStoreError, check_environment

    try:
        check_environment()
    except UnsafeStoreError as exc:
        sys.exit(f"[store-guard] REFUSED: {exc}")
    sys.exit(main())

# EOF
