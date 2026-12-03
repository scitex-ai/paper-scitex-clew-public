# Solver image

The ONE Apptainer image every solver arm runs in — under the SAC driver
(`scripts/_sac_runner`) and the hand-made runner (`scripts/_runner`) alike.
Arms differ only by their declared factors (AGENTS.md, skills, Hermes hooks;
`scripts/_runner/arms.yaml`), never by image.

## Contents

| Layer | What | Pinned by |
|---|---|---|
| base | SAC's own `apptainer-base.def`: Ubuntu 24.04 by digest, dev tools, Hermes (+ TUI) at SAC's pinned commit, SAC's source | SAC tag `v0.39.3` (`build.sh: SAC_TAG`) + the base SIF's sha256 |
| solver | `/opt/venv-agent`: the current SciTeX stack (clew, io, session, dev, umbrella) plus a headless notebook executor (`nbconvert`, `ipykernel`) installed `--no-deps` from `agent-lock.txt` | `agent-lock.txt` sha256 |
| guards | `pip check` allows only the umbrella's pins of leaves `agent-overrides.txt` replaces; import smoke of `stx.io` / `stx.session`; login-shell PATH puts `/opt/venv-agent/bin` first (`/etc/profile.d/zz-agent-venv.sh`); `/opt/agent-versions.json` | `solver.def` sha256 |

SAC's `scitex` layer is NOT used: at v0.39.3 `apptainer-scitex.def` requires
`scitex[all]>=2.30.9`, which is not published (newest: 2.30.8), so it cannot
resolve; the solver stack lives in its own venv anyway.

## Build

```bash
bash scripts/solver_image/build.sh            # or: make solver-image
bash scripts/solver_image/build.sh --lock-only  # recompile agent-lock.txt only
```

1. compiles `agent-requirements.in` (+ `agent-overrides.txt`) into the fully
   pinned `agent-lock.txt` when the inputs are newer;
2. builds SAC's base layer from the SAC `v0.39.3` source through SAC's own
   source-build path (`cli_pkg._image_source_build.build_layer_from_source`,
   the function behind `sac image build base`) into a PRIVATE output dir —
   never `~/.scitex/agent-container/containers`, which the fleet boots from;
3. builds `solver.def` on that base (`apptainer build --fakeroot`);
4. writes `image.lock.json`.

Needs a venv with `scitex-agent-container==0.39.3` (`SAC_PY`; 0.39.3 is not
on PyPI, install from the git tag `v0.39.3`), `apptainer`, `uv`, and >= 50 GB
free on `SOLVER_IMAGE_DIR` and `APPTAINER_TMPDIR` (defaults under
`/scratch/$USER/stx-oneshot-sac/`; neutral names, because SIF and SAC paths are
visible inside a solver container). `--base SIF` reuses an already built base
(`BASE_ORIGIN` documents where it came from in the manifest).

## Pinning

`image.lock.json` (tracked) is the only way specs and drivers reference the
image: SAC tag, base path + sha256, `agent-lock.txt` sha256, `solver.def`
sha256, image name/path/sha256, Hermes version and the key SciTeX package
versions as installed in the image. The image file name
`solver-<id>.sif` is derived from base sha256 + lock sha256 + def sha256, so a
change to any of them yields a new image and a new manifest.
