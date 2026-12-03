#!/bin/bash
# scripts/cohorts/shared/lib/stage_dir.sh
#
# Source this from a cohort dataset script to stage large datasets
# off-volume via a symlink. Symmetric across cohorts — the cohort
# script declares (cohort_slug, relative_subdir, link_path) and this
# helper does the rest. Host-specific staging roots are absorbed by
# the $COHORT_DATA_STAGE_ROOT env var with a Spartan bm043 default.
#
# Convention:
#   /work/data/<cohort_slug>/src/capsules/<rel_subdir>
#         is symlinked to
#   $COHORT_DATA_STAGE_ROOT/<cohort_slug>/<rel_subdir>
#
# Default $COHORT_DATA_STAGE_ROOT on Spartan bm043:
#   /data/projects/punim2354
#
# Override on any host:
#   export COHORT_DATA_STAGE_ROOT=/some/other/path
#
# Or disable entirely (data stays under /work):
#   export COHORT_DATA_STAGE_ROOT=""
#
# Usage:
#   . scripts/cohorts/shared/lib/stage_dir.sh
#   stage_dir <COHORT_SLUG> <REL_SUBDIR> <LINK_PATH>
#
# Where:
#   COHORT_SLUG  e.g. cohort_c_biomysterybench
#   REL_SUBDIR   e.g. datasets--Anthropic--BioMysteryBench-full
#   LINK_PATH    absolute path inside /work that should become the symlink
#                e.g. $DEST/datasets--Anthropic--BioMysteryBench-full
#
# Behavior:
#   - If $COHORT_DATA_STAGE_ROOT is empty: stage_dir is a no-op
#     (returns 0; caller proceeds with files under /work as usual).
#   - If $COHORT_DATA_STAGE_ROOT is set:
#       mkdir -p the stage dir.
#       if LINK_PATH is already the correct symlink: no-op + log
#       if LINK_PATH is a different symlink: hard error
#       if LINK_PATH is a real dir (existing local data to migrate):
#         rsync into stage, replace with symlink (one-time migration)
#       else: create the symlink

# Default — Spartan bm043 project mount with ~1.4 TB free.
COHORT_DATA_STAGE_ROOT="${COHORT_DATA_STAGE_ROOT-/data/projects/punim2354}"
export COHORT_DATA_STAGE_ROOT

stage_dir() {
    local slug="$1"
    local rel="$2"
    local link="$3"

    if [ -z "$slug" ] || [ -z "$rel" ] || [ -z "$link" ]; then
        echo "stage_dir: usage: stage_dir <COHORT_SLUG> <REL_SUBDIR> <LINK_PATH>" >&2
        return 2
    fi

    # Disabled by operator: keep data on /work.
    if [ -z "$COHORT_DATA_STAGE_ROOT" ]; then
        return 0
    fi

    local stage="$COHORT_DATA_STAGE_ROOT/$slug/$rel"
    mkdir -p "$stage"

    if [ -L "$link" ]; then
        local existing
        existing="$(readlink "$link")"
        if [ "$existing" != "$stage" ]; then
            echo "ERROR: $link already symlinks to:" >&2
            echo "         $existing" >&2
            echo "       but stage_dir wants:" >&2
            echo "         $stage" >&2
            echo "       Pick a different COHORT_DATA_STAGE_ROOT or remove the existing link." >&2
            return 1
        fi
        echo "[stage_dir] $link → $stage (already linked)"
    elif [ -d "$link" ]; then
        # One-time migration: existing local dir → stage, then symlink.
        # Use `mv` per top-level entry (rather than rsync, which isn't
        # present in the SAC SIF) — mv handles cross-FS as per-entry
        # copy+delete with no transient doubling of disk usage.
        # `dotglob` makes `*` match dotfiles like .cache/ and .locks/.
        echo "[stage_dir] migrating $link → $stage (mv per-entry; may take a while)"
        (
            cd "$link"
            shopt -s nullglob dotglob
            for item in *; do
                mv -- "$item" "$stage/"
            done
        )
        rmdir "$link" 2>/dev/null || rm -rf "$link"
        ln -s "$stage" "$link"
        echo "[stage_dir] migration complete; $link is now a symlink"
    else
        # Fresh: just create the symlink.
        local link_parent
        link_parent="$(dirname "$link")"
        mkdir -p "$link_parent"
        ln -s "$stage" "$link"
        echo "[stage_dir] created symlink $link → $stage"
    fi
}
# EOF
