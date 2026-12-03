#!/usr/bin/env python3
"""Deterministic capsule sampler for paper-scitex-clew Step 1 / Step 2.

Reads scripts/cohorts/<x>/capsules.txt, filters to capsules that have
extracted data on disk (and not in the operator skip list), then
`random.Random(seed).sample(...)` picks K deterministically.

For cohort C, only 5 problems exist on disk; we always pick all of them
(equivalent to sample(K=5)). We also emit the problem-NN -> upstream
hb-id mapping read from each problem-NN/problem_id.txt because
clew_real_runner.py keys cohort-C lookup on the upstream `id`, not the
ordinal dir name.

Step 2 (model-gradient) sample = first STEP2_PREFIX entries of the same
seeded list, so the small subset is by construction a STRICT prefix of
the Step 1 sample.

Output: runs/_experiment_v2/manifests/sample_seed_<seed>.json
"""
from __future__ import annotations
import json
import os
import random
import sys
from pathlib import Path

# REPO holds the tracked manifests (capsules.txt etc.); DATA_REPO holds the
# extracted-capsule trees (gitignored on the worktree but present at /work).
# When PAPER_SCITEX_CLEW_ROOT is set, both default to it; otherwise REPO is
# this worktree (so the manifest writer commits artifacts here) and DATA_REPO
# is /work (which has the 17GB extracted data on disk).
# Repo-root anchor SSoT. NEVER count parent directories here (this used to
# be `parents[2]`) -- see scripts/_shared/_paths.py.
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

REPO = project_root(__file__)
DATA_REPO = Path(os.environ.get("PAPER_SCITEX_CLEW_ROOT", "/work"))
DEFAULT_SEED = 20260531
DEFAULT_K = 20
STEP2_PREFIX = 5

COHORTS = {
    "A": dict(cap_list_dir="a_corebench",        data_dir="cohort_a_corebench"),
    "B": dict(cap_list_dir="b_bixbench",         data_dir="cohort_b_bixbench"),
    "C": dict(cap_list_dir="c_biomysterybench",  data_dir="cohort_c_biomysterybench"),
}

# Cohort B operator-triaged bad capsules (run_sampled.sh skip list).
SKIP = {"B": {"bix-8", "bix-31", "bix-36", "bix-41"}}


def cohort_c_id_map(extract_root: Path) -> dict[str, str]:
    """problem-NN -> upstream hb-id (from problem_id.txt)."""
    mp = {}
    for d in sorted(extract_root.glob("problem-*")):
        pid_file = d / "problem_id.txt"
        if pid_file.exists():
            mp[d.name] = pid_file.read_text().strip()
    return mp


def sample_cohort(cohort: str, seed: int, k: int) -> dict:
    cfg = COHORTS[cohort]
    cap_list = REPO / "scripts/cohorts" / cfg["cap_list_dir"] / "capsules.txt"
    extract_root = DATA_REPO / "data" / cfg["data_dir"] / "src/capsules_extracted"
    all_caps = [l.strip() for l in cap_list.read_text().splitlines() if l.strip()]
    skip = SKIP.get(cohort, set())
    available = [c for c in all_caps if c not in skip and (extract_root / c).exists()]

    rng = random.Random(seed)
    if k >= len(available):
        picked = list(available)
        truncated_to_max = True
    else:
        picked = rng.sample(available, k)
        truncated_to_max = False

    out = {
        "cohort": cohort,
        "seed": seed,
        "k_requested": k,
        "k_picked": len(picked),
        "n_available": len(available),
        "truncated_to_max": truncated_to_max,
        "capsules_step1": picked,
        "capsules_step2": picked[:STEP2_PREFIX],
    }
    if cohort == "C":
        out["problem_to_hbid"] = cohort_c_id_map(extract_root)
        # If extract_root didn't have problem_id.txt (gitignored data tree),
        # silently fall through (caller will see empty map and can refresh).
        out["capsules_step1_hbid"] = [out["problem_to_hbid"][p] for p in picked]
        out["capsules_step2_hbid"] = [out["problem_to_hbid"][p] for p in picked[:STEP2_PREFIX]]
    return out


def build_manifest(seed: int = DEFAULT_SEED, k: int = DEFAULT_K) -> dict:
    return {
        "seed": seed,
        "k_requested": k,
        "step2_prefix": STEP2_PREFIX,
        "cohorts": {c: sample_cohort(c, seed, k) for c in ("A", "B", "C")},
        "notes": [
            "Deterministic via random.Random(seed).sample(available, k).",
            "available = capsules.txt minus skip list minus not-on-disk.",
            "Cohort C: only 5 problems on disk; we take all 5 (k_picked=5).",
            "Step 2 = first STEP2_PREFIX entries of the same picked list "
            "(prefix-subset of Step 1).",
        ],
    }


def main() -> int:
    m = build_manifest()
    out = REPO / "runs/_experiment_v2/manifests/sample_seed_20260531.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(m, indent=2) + "\n")
    print(f"wrote {out}")
    for c, info in m["cohorts"].items():
        print(f"  cohort {c}: picked {info['k_picked']}/{info['n_available']} "
              f"(req={info['k_requested']}, trunc={info['truncated_to_max']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
