# SAC SIF snapshot — 2026-05-25, v0.18.0

Frozen record of the **scitex-agent-container** SIF that
``proj-paper-scitex-clew`` was running inside when the cohort-A spec
emitter (PR #55) landed and the preliminary 3-capsule smoke spec set
(``capsule-7038571``, ``bix-01``, ``problem-01``) was emitted. Captured
from inside the running SIF on 2026-05-25, before any v0.20.0 / v0.21.0
rebuild changes what the spec emitter targets.

## Identity

| Field | Value |
|---|---|
| Captured-at | 2026-05-25 (inside the running SAC SIF as `proj-paper-scitex-clew`) |
| Host-side SIF path | `/home/ywatanabe/scitex-images/sac-base-rtk-slurm-20260524.sif` |
| Build date (per `labels.json`) | 2026-05-24 09:21:13 JST |
| `SAC` (scitex-agent-container) | **0.18.0** |
| `scitex-agent-container` git ref | `9062a4dcc382e5b3fdedac22f773bb0a9eeef421` |
| `claude-agent-sdk` | 0.1.72 |
| Python | 3.12.3 |
| Apptainer (build-time) | 1.3.3 |
| Base image | `docker://ubuntu:24.04` |
| `org.scitex.layer` | `base` (sac-base-rtk-slurm variant) |
| `org.scitex.runtime` | `apptainer` |
| `org.scitex.contains` | `git gh node npm rustc cargo fd bat eza rg tree uv pipx mermaid prettier eslint jsonlint` |

Inventory totals: **314 dpkg packages**, **60 pip packages** in
`/opt/venv-sac`, **5 npm globals** in `/opt/npm-global`. Same scope as
`scitex-container freeze` emits (lock files cover apt + pip + npm).

## What this baseline pins

- The exact set of pip wheels (top-level + transitive) the
  `claude_session` runner imports when SAC starts a child agent in
  this SIF.
- The exact dpkg version of every system package that any %post step
  installed (apt-update, `ca-certificates`, `tini`, `munge`, …).
- The exact npm global set powering the playbook's rendering helpers
  (mermaid-cli, prettier, eslint, jsonlint).
- The exact Singularity recipe (``Singularity.def``) baked into this
  SIF — useful for diffing against a future v0.20.0 rebuild even when
  the upstream recipe in `scitex-agent-container` has moved.

## Notable variant: ``sac-base-rtk-slurm`` (vs canonical ``apptainer-scitex``)

The filename embeds `rtk-slurm` rather than the canonical
`apptainer-scitex` slug. Per the recipe captured here, this build adds
the **SLURM-in-SIF prereq** (ADR-0010 Phase 2 sequel): munge +
libmunge2 in the SIF, with the SLURM `sbatch`/`squeue`/`sacct`
binaries host-bound at runtime (host-aware), so an agent inside this
SIF can submit SLURM jobs directly. This matches operator's Track-2
plan for the cohort fleet running on Spartan compute nodes.

## Recipe (``Singularity.def``)

The exact `%post` baked into this SIF is co-located. Two notes for
reproducibility-grade rebuild:

1. The base layer pulls `docker://ubuntu:24.04` by tag, NOT by
   digest. A re-pull of `ubuntu:24.04` at a future date may differ;
   `dpkg-lock.txt` captures the actual installed versions if the
   digest drift matters for downstream attestation.
2. `pip install` uses `uv pip install --python /opt/venv-sac/bin/python`
   with `claude-agent-sdk` + `scitex[all]` +
   `git+https://github.com/ywatanabe1989/scitex-agent-container.git@develop`.
   The `@develop` pin makes the SAC version itself a moving target;
   `requirements-lock.txt` records the actual resolved git ref
   (`9062a4dc...`) and the resolved transitive deps.

## How clew references this snapshot

The cohort spec emitter (PR #55, ``scripts/cohorts/_shared/spec/``)
records `spec.apptainer.image` as the host-side SIF path. Future
verifier or Clew claim chains can pair a capsule's
`data/results/claims.json` with this snapshot dir to attest:

> "this capsule ran on a SIF whose pip set was exactly
> `requirements-lock.txt`, dpkg set was exactly `dpkg-lock.txt`,
> npm set was exactly `node-lock.txt`, and the recipe was exactly
> `Singularity.def`."

When the operator's Track-1 reproducible-build work (issue
`scitex-agent-container#194`) lands, this snapshot dir becomes the
clew-side replacement target — replace these hand-captured lock
files with the canonical artifacts `scitex-container freeze`
produces (`.def-hash` + the three lock files).

## Capture method (one-shot, from inside the running SIF)

```bash
SNAP=.scitex/agent-container/snapshots/<date>-sac-<sac-ver>
mkdir -p "$SNAP"

# 1. pip
/opt/venv-sac/bin/pip freeze > "$SNAP/requirements-lock.txt"

# 2. dpkg
dpkg-query -W -f='${Package}=${Version}\n' > "$SNAP/dpkg-lock.txt"

# 3. npm globals (JSON)
npm list -g --depth=0 --json > "$SNAP/node-lock.txt"

# 4. Singularity recipe (baked into the SIF)
cp /.singularity.d/Singularity   "$SNAP/Singularity.def"

# 5. Apptainer build labels
cp /.singularity.d/labels.json   "$SNAP/labels.json"
```

Repeat this on every SIF rebuild to keep an audit trail.
