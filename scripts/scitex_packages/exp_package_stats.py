#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""EXP Package Stats: live inventory of scitex-io formats and scitex-linter rules.

Living experiment — runs at manuscript-build time. Every number the paper
cites (format count, linter rule count) comes from this script's
summary.json, registered as a claim via sw.claim.add().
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

import collections
import hashlib
import json
from pathlib import Path  # noqa: E402

import scitex as stx

# Repo-root anchor. NEVER count parent directories here -- the depth of this
# file is not a fact about the project, and a count that is right today writes
# to <repo>/scripts/data/ tomorrow while still printing PASS. The rule and the
# incident it comes from are documented in scripts/_shared/_paths.py.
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

PROJECT_ROOT = str(project_root(__file__))
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "data", "exp_package_stats")


def inventory_scitex_io():
    fmts = stx.io.list_formats()
    save_ext = set(fmts["save"]["builtin"])
    load_ext = set(fmts["load"]["builtin"]) - {""}
    both = sorted(save_ext & load_ext)
    load_only = sorted(load_ext - save_ext)
    save_only = sorted(save_ext - load_ext)
    union = sorted(save_ext | load_ext)
    return {
        "n_save": len(save_ext),
        "n_load": len(load_ext),
        "n_unique_extensions": len(union),
        "n_both_load_and_save": len(both),
        "n_load_only": len(load_only),
        "n_save_only": len(save_only),
        "extensions_both": both,
        "extensions_load_only": load_only,
        "extensions_save_only": save_only,
    }


def inventory_scitex_linter():
    import scitex_linter

    rules = scitex_linter.list_rules()
    cats = collections.Counter(r.category for r in rules)
    return {
        "package_version": getattr(scitex_linter, "__version__", "unknown"),
        "n_rules": len(rules),
        "n_categories": len(cats),
        "categories": dict(cats),
        "rule_ids": [r.id for r in rules],
    }


def sha256_of_obj(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


@stx.session
def main(
    CONFIG=stx.INJECTED,
    logger=stx.INJECTED,
):
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    io_stats = inventory_scitex_io()
    linter_stats = inventory_scitex_linter()

    summary = {
        "experiment": "exp_package_stats",
        "description": "Live inventory of scitex-io formats and scitex-linter rules",
        "scitex_io": io_stats,
        "scitex_linter": linter_stats,
    }
    summary["content_hash"] = sha256_of_obj(summary)

    summary_path = os.path.join(OUTPUT_DIR, "summary.json")
    stx.io.save(summary, summary_path)

    print(f"\n{'=' * 60}")
    print("EXP_PACKAGE_STATS")
    print(f"{'=' * 60}")
    print(f"scitex-io:")
    print(f"  unique extensions:     {io_stats['n_unique_extensions']}")
    print(f"  save handlers:         {io_stats['n_save']}")
    print(f"  load handlers:         {io_stats['n_load']}")
    print(f"  both load+save:        {io_stats['n_both_load_and_save']}")
    print(f"scitex-linter (v{linter_stats['package_version']}):")
    print(f"  rules:                 {linter_stats['n_rules']}")
    print(f"  categories:            {linter_stats['n_categories']}")
    for cat, n in sorted(linter_stats["categories"].items(), key=lambda x: -x[1]):
        print(f"    {cat:15s}: {n}")
    print(f"content hash: {summary['content_hash'][:16]}...")
    print(f"{'=' * 60}")

    return 0


if __name__ == "__main__":
    sys.exit(main())

# EOF
