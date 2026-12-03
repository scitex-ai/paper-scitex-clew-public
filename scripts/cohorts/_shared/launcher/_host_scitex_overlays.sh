#!/usr/bin/env bash
# _host_scitex_overlays.sh — append scitex/scitex_clew host-src overlay
# args to GEN_EXTRA (scitex arm only).
#
# Sourced by spartan_one_capsule.sh (same pattern as _gen_model_args.sh /
# _autocompact.sh: extracted 2026-07-07 to keep the launcher under the
# 512-line cap while flipping the clew overlay to opt-in / default-off).
#
# Contract: caller has declared the GEN_EXTRA array and set ARM; this
# helper appends in caller scope (source it, do not exec it). No-op on the
# plain arm — the no-skill baseline must work without scitex packages
# (Q2 paired-comparison apples-to-apples).
#
# Two overlays (lead msg ff6b6953 + SAC owner relay 0fe078b0, 2026-06-06):
#   scitex       — bind host scitex over the SIF (default ON). The
#                  sac-base.sif workaround for sac-scitex.sif's squashfuse_ll
#                  FATAL (apptainer 1.3.3, task #25) needs this so the agent
#                  can `import scitex` natively without paying the
#                  ~30s/capsule `pip install scitex` cost the v5 derisk
#                  captured (also kills the PyPI-network failure mode for the
#                  49-array).
#   scitex_clew  — OPT-IN, default OFF (2026-07-07); see the block for why.
#
# Resolution order per package: CLEW_HOST_<PKG>_SRC env (operator override)
# > PAPER_SCITEX_CLEW_HOST_<PKG>_SRC env (global default) > per-package
# default. Skipped (warning) if the resolved dir doesn't exist — the bind
# would FATAL apptainer otherwise.

clew_host_scitex_overlays() {
    # scitex-arm-only; no-op for the plain (no-skill) baseline.
    [ "${ARM}" = "scitex" ] || return 0

    HOST_SCITEX_SRC="${CLEW_HOST_SCITEX_SRC:-${PAPER_SCITEX_CLEW_HOST_SCITEX_SRC:-/data/gpfs/projects/punim0264/${USER:-$(id -un)}/scitex-python/src/scitex}}"
    if [ -d "${HOST_SCITEX_SRC}" ]; then
        GEN_EXTRA+=(--host-scitex-src "${HOST_SCITEX_SRC}")
    else
        echo "[spartan_one_capsule] WARN: host-scitex-src not found at ${HOST_SCITEX_SRC}" >&2
        echo "[spartan_one_capsule]   agent will see ModuleNotFoundError on \`import scitex\`" >&2
        echo "[spartan_one_capsule]   override with CLEW_HOST_SCITEX_SRC=<path> or clone scitex-python there" >&2
    fi

    # scitex_clew host-src overlay — OPT-IN, default OFF (2026-07-07).
    # WHY DEFAULT OFF: the 2026-07-07 scitex-hpc SIF rebuild BAKES
    # scitex-clew 0.17.0, which HAS the `register-source` subcommand the
    # source-gate needs. This overlay used to DEFAULT to the canonical
    # Spartan checkout and bind it OVER the SIF's baked package whenever that
    # dir existed — but on Spartan that path
    # (/data/.../scitex-clew/src/scitex_clew) is a STALE v0.2.9 checkout with
    # NO register-source, so the overlay silently DOWNGRADED the baked 0.17.0
    # back to 0.2.x and re-introduced the clew-drift that aborted the
    # source-gate (Spartan job 26892383). We now TRUST the baked clew: inject
    # the overlay ONLY when the operator explicitly points
    # CLEW_HOST_SCITEX_CLEW_SRC (or its PAPER_SCITEX_CLEW_HOST_SCITEX_CLEW_SRC
    # global-default twin) at a real dir — the escape hatch clew developers
    # use to test an unreleased checkout.
    HOST_SCITEX_CLEW_SRC="${CLEW_HOST_SCITEX_CLEW_SRC:-${PAPER_SCITEX_CLEW_HOST_SCITEX_CLEW_SRC:-}}"
    if [ -n "${HOST_SCITEX_CLEW_SRC}" ] && [ -d "${HOST_SCITEX_CLEW_SRC}" ]; then
        echo "[spartan_one_capsule] host-scitex-clew-src overlay ON (opt-in): ${HOST_SCITEX_CLEW_SRC}" >&2
        echo "[spartan_one_capsule]   overriding the SIF-baked clew 0.17.0 with this host checkout" >&2
        GEN_EXTRA+=(--host-scitex-clew-src "${HOST_SCITEX_CLEW_SRC}")
    elif [ -n "${HOST_SCITEX_CLEW_SRC}" ]; then
        echo "[spartan_one_capsule] WARN: CLEW_HOST_SCITEX_CLEW_SRC set but not a directory: ${HOST_SCITEX_CLEW_SRC}" >&2
        echo "[spartan_one_capsule]   ignoring the overlay; using the SIF-baked clew 0.17.0 (has register-source)" >&2
    else
        echo "[spartan_one_capsule] using SIF-baked scitex_clew (0.17.0, has register-source); host-src overlay OFF" >&2
        echo "[spartan_one_capsule]   opt in via CLEW_HOST_SCITEX_CLEW_SRC=<path> to overlay a host checkout instead" >&2
    fi
}
