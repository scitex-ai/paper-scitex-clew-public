#!/usr/bin/env bash
# Build the solver image: the ONE image every solver arm runs in.
#
#   build.sh [--base SIF] [--out-dir DIR] [--lock-only] [--manifest-only SIF]
#
# 1. lock   : compile agent-requirements.in (+ agent-overrides.txt) into the
#             fully pinned agent-lock.txt (python 3.12) unless it is current.
# 2. base   : build SAC's own base layer (apptainer-base.def: Ubuntu by
#             digest, dev tools, Hermes at a pinned commit) at the pinned SAC
#             tag SAC_TAG, through SAC's supported source-build path
#             (cli_pkg._image_source_build.build_layer_from_source — the
#             function behind `sac image build base`), into OUR output dir
#             (never ~/.scitex/agent-container/containers, which the fleet
#             boots from). --base SIF skips this and uses that SIF instead
#             (recorded as such in the manifest).
# 3. solver : render solver.def over the base and `apptainer build --fakeroot`.
#             It adds /opt/venv-agent installed --no-deps from the lock, a
#             pip-check guard, the login-shell PATH and /opt/agent-versions.json.
# 4. manifest: write image.lock.json (tracked) — SAC tag, base sha256, lock
#             sha256, def sha256, image path + sha256, key package versions.
#             Specs and the SAC driver reference the image ONLY via it.
#
# Why not SAC's scitex layer: at v0.39.3 apptainer-scitex.def requires
# scitex[all]>=2.30.9, which is not published (PyPI newest: 2.30.8), so that
# layer cannot resolve. The solver stack lives in its own venv anyway.
#
# Env: SAC_PY (python of a venv with scitex-agent-container==$SAC_TAG; default
# /scratch/$USER/stx-oneshot-sac/sac-venv/bin/python), SOLVER_IMAGE_DIR
# (default /scratch/$USER/stx-oneshot-sac/images),
# APPTAINER_TMPDIR (default $SOLVER_IMAGE_DIR/tmp). Needs >= 50 GB free there.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
SAC_TAG=v0.39.3
# Neutral paths: SIF and SAC-install paths are visible inside a solver
# container (mountinfo), so they never carry this repo's name.
SAC_PY=${SAC_PY:-/scratch/$USER/stx-oneshot-sac/sac-venv/bin/python}
OUT_DIR=${SOLVER_IMAGE_DIR:-/scratch/$USER/stx-oneshot-sac/images}
export APPTAINER_TMPDIR=${APPTAINER_TMPDIR:-$OUT_DIR/tmp}
MIN_FREE_GB=${SOLVER_IMAGE_MIN_FREE_GB:-50}
BASE=""
LOCK_ONLY=0
MANIFEST_ONLY=""
while [ $# -gt 0 ]; do
    case "$1" in
        --base) BASE=$2; shift 2 ;;
        --out-dir) OUT_DIR=$2; shift 2 ;;
        --lock-only) LOCK_ONLY=1; shift ;;
        --manifest-only) MANIFEST_ONLY=$2; shift 2 ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done

IN=$HERE/agent-requirements.in
OVR=$HERE/agent-overrides.txt
LOCK=$HERE/agent-lock.txt
MANIFEST=$HERE/image.lock.json

# ---- 1. lock ---------------------------------------------------------------
if [ ! -s "$LOCK" ] || [ "$IN" -nt "$LOCK" ] || [ "$OVR" -nt "$LOCK" ]; then
    # Relative paths from $HERE: the lock's `# via` annotations (and so its
    # sha256) must not depend on the checkout location.
    (cd "$HERE" && uv pip compile --python-version 3.12 --no-header \
        --override agent-overrides.txt agent-requirements.in -o agent-lock.txt)
fi
[ "$LOCK_ONLY" = 1 ] && { echo "lock: $LOCK"; exit 0; }

sha() { sha256sum "$1" | cut -d' ' -f1; }

write_manifest() {  # $1 image  $2 base  $3 base_origin
    local img=$1 base=$2 origin=$3
    local versions
    versions=$(apptainer exec --containall --cleanenv "$img" cat /opt/agent-versions.json)
    local hermes
    hermes=$(apptainer exec --containall --cleanenv "$img" \
        /opt/hermes-agent/.venv/bin/python -c 'import hermes_cli; print(hermes_cli.__version__)' \
        2>/dev/null || echo unknown)
    local hermes_commit
    hermes_commit=$(apptainer exec --containall --cleanenv "$img" cat /opt/hermes-agent/SAC_UPSTREAM_COMMIT)
    VERSIONS=$versions HERMES=$hermes HERMES_COMMIT=$hermes_commit python3 - "$MANIFEST" "$img" "$base" "$origin" \
        "$SAC_TAG" "$(sha "$LOCK")" "$(sha "$HERE/solver.def")" "$(sha "$img")" "$(sha "$base")" <<'PY'
import json, os, sys
out, img, base, origin, tag, lock_sha, def_sha, img_sha, base_sha = sys.argv[1:]
v = json.loads(os.environ["VERSIONS"])
pk = v["packages"]
keys = ("scitex", "scitex-clew", "scitex-io", "scitex-session", "scitex-dev",
        "scitex-logging", "scitex-sdk", "scitex-ui", "scitex-live-paper")
doc = {
    "image": os.path.basename(img),
    "image_path": img,
    "image_sha256": img_sha,
    "base": {"origin": origin, "sac_tag": tag, "path": base, "sha256": base_sha},
    "lock_sha256": lock_sha,
    "solver_def_sha256": def_sha,
    "agent_venv": {"python": v["python"], "python_version": v["python_version"],
                   "lock_sha256_in_image": v["lock_sha256"]},
    "hermes_version": os.environ.get("HERMES", "unknown"),
    "hermes_commit": os.environ["HERMES_COMMIT"].strip(),
    "key_packages": {k: pk.get(k) for k in keys},
}
assert doc["agent_venv"]["lock_sha256_in_image"] == lock_sha, "image lock != tracked lock"
with open(out, "w") as fh:
    json.dump(doc, fh, indent=1, sort_keys=True)
    fh.write("\n")
print("manifest:", out)
PY
}

if [ -n "$MANIFEST_ONLY" ]; then
    test -n "$BASE" || { echo "--manifest-only needs --base" >&2; exit 2; }
    write_manifest "$MANIFEST_ONLY" "$BASE" "${BASE_ORIGIN:-given}"
    exit 0
fi

# ---- pre-flight: disk --------------------------------------------------------
mkdir -p "$OUT_DIR" "$APPTAINER_TMPDIR"
for d in "$OUT_DIR" "$APPTAINER_TMPDIR"; do
    free=$(df -BG --output=avail "$d" | tail -1 | tr -dc 0-9)
    [ "$free" -ge "$MIN_FREE_GB" ] || { echo "only ${free} GB free on $d (< $MIN_FREE_GB)" >&2; exit 1; }
done

# ---- 2. base -------------------------------------------------------------------
# BASE_ORIGIN documents where a --base SIF came from (e.g. an earlier step-2
# build of the same SAC tag); without it a given base is recorded as "given".
ORIGIN="${BASE_ORIGIN:-given}"
if [ -z "$BASE" ]; then
    ORIGIN="sac-${SAC_TAG}:apptainer-base.def"
    have=$("$SAC_PY" -c 'import importlib.metadata as m; print(m.version("scitex-agent-container"))')
    [ "v$have" = "$SAC_TAG" ] || { echo "SAC_PY has sac $have, need $SAC_TAG" >&2; exit 1; }
    # SAC state (hermes source cache, build lock) goes to a private root.
    SCITEX_DIR=$OUT_DIR/sac-state "$SAC_PY" - "$OUT_DIR/base" <<'PY'
import sys
from pathlib import Path
from scitex_agent_container.cli_pkg import _image_source_build as sb
from scitex_agent_container.cli_pkg import image_group as g
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
pkg_root = g._RECIPES_DIR.parent
sb.assert_source_provenance(pkg_root)
sif = sb.build_layer_from_source(layer="base", def_path=g._RECIPES_DIR / g._LAYERS["base"],
                                 pkg_root=pkg_root, output_dir=out, force=True)
print("base:", sif.resolve())
PY
    BASE=$(readlink -f "$OUT_DIR/base/sac-base/sac-base.sif")
fi
test -f "$BASE" || { echo "base image not found: $BASE" >&2; exit 1; }
BASE=$(readlink -f "$BASE")
BASE_SHA=$(sha "$BASE")

# ---- 3. solver -----------------------------------------------------------------
ID=$(printf '%s %s %s\n' "$BASE_SHA" "$(sha "$LOCK")" "$(sha "$HERE/solver.def")" | sha256sum | cut -c1-12)
OUT=$OUT_DIR/solver-$ID.sif
if [ ! -f "$OUT" ]; then
    CTX=$(mktemp -d "$APPTAINER_TMPDIR/solver-ctx.XXXXXX")
    trap 'rm -rf "$CTX"' EXIT
    cp "$LOCK" "$CTX/agent-lock.txt"
    cp "$OVR" "$CTX/agent-overrides.txt"
    sed "s#{{ BASE_SIF }}#$BASE#" "$HERE/solver.def" > "$CTX/solver.def"
    (cd "$CTX" && apptainer build --fakeroot --force "$OUT.partial" solver.def)
    mv -f "$OUT.partial" "$OUT"
fi
echo "image: $OUT"

# ---- 4. manifest ---------------------------------------------------------------
write_manifest "$OUT" "$BASE" "$ORIGIN"
