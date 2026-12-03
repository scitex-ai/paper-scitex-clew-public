#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: scripts/cohorts/_shared/launcher/_seed_sources.py
"""Seed the per-capsule clew SOURCE ANCHORS (sources.json) — scitex arm only.

WHY THIS EXISTS
---------------
The scitex arm's submission gate enforces ``clew-source-reachability``
(see ``gate_config/scitex.yaml``). A claim is ``is_grounded`` only when at
least one file in its provenance chain matches a **registered source
anchor** (path + content hash) recorded in ``<workdir>/.scitex/clew/
sources.json``.

``stx.io.load`` records the file it read into the run's ``file_hashes``
(a provenance EDGE), but that does NOT register the source ANCHOR. Only
``clew register-source`` writes ``sources.json``. If the launcher never
seeds it, every value-grounded claim is *unsourced* and the gate BLOCKS
the whole capsule.

The solver must NOT self-register (integrity: it could then launder any
value by registering whatever it read or fabricated). Registration is a
HOST action performed here, from a curated DATA-ONLY allow-list.

TWO MODES
---------
* UNSIGNED (default): run ``clew register-source`` in-container per-run (the
  path documented below). Integrity rests on the solver being unable to reach
  register-source — but a fabricated dataset that the solver DOES manage to
  register would still ground (laundering risk).
* SIGNED (``CLEW_SIGNED=1``): seed a pre-signed, COMMITTED manifest +
  ``signing.pub`` (copy, NOT re-register — register-source DROPS the
  signature). The in-container gate (clew>=0.15) then ENFORCES the Ed25519
  signature: a solver that re-registers a fabricated dataset invalidates the
  signature → the manifest is UNTRUSTED → it grounds NOTHING → BLOCK. See
  ``_seed_signed.py`` for the full block-logic.

PATH NAMESPACE — THE SUBTLE PART (read before editing)
------------------------------------------------------
``is_grounded`` matches the registered anchor to the run's recorded input
path by RESOLVED ABSOLUTE PATH + hash. Both the solver's ``stx.io.load``
and clew's ``register-source`` call ``Path(...).resolve()``. So the anchor
MUST be registered with the exact path the solver will record.

The solver runs INSIDE the capsule container and loads capsule data via
the ``/input`` bind mount. Therefore ``register-source`` must ALSO run
inside the SAME container (``apptainer exec`` with the SAME ``/input``
bind) and register the CONTAINER paths — never the host pre-bind path
(``/data/.../stage/<cap>/...``), which would resolve differently and never
match (→ unsourced → BLOCK). Confirmed by the clew owner 2026-07-04.

Container path construction (``--input-prefix``, default ``/input/input``):
  * The spec emitter binds the capsule dir at ``/input`` (``_binds.py``:
    ``{paths['capsule']}:/input:ro``).
  * For cohort A on the ``for_solver`` layout (``_config.py``
    ``capsule_root_rel=.../for_solver``) the capsule dir's data lives under
    an ``input/`` SUBDIR (``<capsule>/input/{code,data,...}``).
  * The ``cohortA_safe_sources.json`` entries are ``input/``-relative
    (e.g. ``data/normal_train.csv``).
  * ⇒ container path = ``/input`` (mount) + ``input/`` (subdir) + rel =
    ``/input/input/<rel>``  — a DOUBLED ``input``.

  If a single-capsule dry-run shows the solver records ``/input/<rel>``
  instead (i.e. ``/input`` maps straight at the data root), pass
  ``--input-prefix /input`` — no code change. This is the one namespace
  knob the operator should confirm against a run's ``file_hashes`` before
  the full re-run (clew owner's verify step: ``clew list-sources`` abspath
  must equal the run's recorded input path BYTE-IDENTICAL).

WHICH clew (the version subtlety)
---------------------------------
This helper PREFERS the SOLVER-VENV clew (0.11.0) at ``$CLEW_SOLVER_VENV``
(=/data/.../solver-venv, identity-bound into the container via the spec's
solver-venv bind) — the SAME env the solver drives ``add_claim`` /
``verify_all_claims`` through (``$SOLVER_PYTHON``) — so the anchor is
registered with the exact clew the solver later verifies against. Since the
2026-07-07 SIF rebuild the SIF-baked clew is 0.17.0 and DOES have
``register-source``, so a *bare* ``clew`` is now a VALID resolution when the
``--host-scitex-clew-src`` overlay is off (pre-rebuild the SIF baked 0.2.x
with none, and a stale opt-in overlay could still bind an old checkout).
This helper therefore derives ``<solver-venv>/bin/clew`` from the spec's
``SOLVER_PYTHON`` env (see the clew-bin resolution in ``main``). The
gate-venv clew (0.9.0) READS the produced ``sources.json`` —
cross-version-compatible (proven). It still fails LOUD if the resolved clew
has no ``register-source`` (or writes no ``sources.json``), so a
mis-provisioned solver-venv surfaces at seed time rather than as a
mysterious gate block 4 minutes into every capsule.
"""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import subprocess
import sys
from pathlib import Path

# Repo-root anchor SSoT. NEVER count parent directories -- see
# scripts/_shared/_paths.py for the rule and the incident behind it.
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
from _shared._paths import project_root as _project_root  # noqa: E402
from _shared._subenv import APPTAINER_NAMES, child_env  # noqa: E402

# Keys in cohortA_safe_sources.json (SSoT lives on Spartan at
# $CLEW_COHORT_SAFE_SOURCES). Structure verified 2026-07-04:
#   safe_sources:               {capsule_id: [input/-relative path, ...]}
#   capsules_still_zero_source: [capsule_id, ...]   (SKIP — cannot ground)
#   hand_added_outside_data:    {capsule_id: [input/-relative path, ...]}
_K_SAFE = "safe_sources"
_K_ZERO = "capsules_still_zero_source"
_K_HAND = "hand_added_outside_data"


def _log(msg: str) -> None:
    print(f"[seed-sources] {msg}", file=sys.stderr, flush=True)


def _load_manifest(safe_sources_path: Path) -> dict:
    if not safe_sources_path.is_file():
        raise SystemExit(
            f"[seed-sources] FATAL: safe-sources file not found: "
            f"{safe_sources_path}. This is the DATA-ONLY source allow-list "
            f"(per-capsule input/-relative paths). Point $CLEW_COHORT_SAFE_"
            f"SOURCES at it, or set CLEW_SKIP_SOURCE_SEED=1 for an "
            f"intentional ungrounded/baseline run."
        )
    with safe_sources_path.open() as fh:
        data = json.load(fh)
    for key in (_K_SAFE, _K_ZERO, _K_HAND):
        if key not in data:
            raise SystemExit(
                f"[seed-sources] FATAL: {safe_sources_path} missing key "
                f"'{key}'. Keys present: {sorted(data)}"
            )
    return data


def _rel_paths_for_capsule(data: dict, capsule_id: str) -> list[str] | None:
    """Return the ordered, de-duped input/-relative path list, or None to SKIP.

    None means the capsule is in ``capsules_still_zero_source`` (it has no
    groundable data source and is excluded from the effective 79) — the
    caller seeds nothing for it.
    """
    if capsule_id in set(data[_K_ZERO]):
        _log(
            f"{capsule_id}: in capsules_still_zero_source -> SKIP "
            f"(no groundable data source; excluded from the effective 79)."
        )
        return None

    safe = data[_K_SAFE]
    if capsule_id not in safe:
        raise SystemExit(
            f"[seed-sources] FATAL: {capsule_id} is neither in "
            f"'{_K_SAFE}' nor '{_K_ZERO}' of the safe-sources manifest. "
            f"The manifest covers {len(safe)} capsules + "
            f"{len(data[_K_ZERO])} zero-source. Refusing to guess."
        )

    rels: list[str] = list(safe[capsule_id])
    # capsule-074 (and any future entry) carries raw inputs that live
    # OUTSIDE data/ — merge them in (same input/-relative namespace).
    hand = data[_K_HAND].get(capsule_id, [])
    if hand:
        _log(f"{capsule_id}: merging {len(hand)} hand_added_outside_data path(s).")
    seen: set[str] = set()
    merged: list[str] = []
    for rel in [*rels, *hand]:
        rel = rel.lstrip("/")
        if rel and rel not in seen:
            seen.add(rel)
            merged.append(rel)
    return merged


def _container_paths(rels: list[str], input_prefix: str) -> list[str]:
    return [posixpath.join(input_prefix, rel) for rel in rels]


def _expand(field: str) -> str:
    """Expand a leading ``~`` (apptainer does NOT expand ~ in --bind/image)."""
    return os.path.expanduser(field) if field.startswith("~") else field


def _expand_bind(bind: str) -> str:
    # bind = "src:dst[:mode]" — expand ~ in each colon field independently.
    return ":".join(_expand(part) for part in bind.split(":"))


def _spec_mounts(spec_path: Path) -> tuple[str, list[str], dict[str, str]]:
    """Return (image, binds, env) from the emitted spec.yaml.

    We reuse the SPEC's OWN binds + env verbatim so ``register-source``
    runs in a mount namespace byte-identical to the solver's — the only
    way to guarantee the ``/input`` anchor path the solver will record.
    """
    try:
        import yaml  # provided by the repo .venv (scitex dep)
    except ImportError as exc:  # pragma: no cover
        raise SystemExit(
            f"[seed-sources] FATAL: PyYAML unavailable in the launcher "
            f"python ({sys.executable}); cannot parse {spec_path}. {exc}"
        ) from exc
    with spec_path.open() as fh:
        doc = yaml.safe_load(fh)
    try:
        appt = doc["spec"]["apptainer"]
        image = _expand(str(appt["image"]))
        binds = [_expand_bind(str(b)) for b in appt.get("binds", [])]
        env = {str(k): str(v) for k, v in (appt.get("env", {}) or {}).items()}
    except (KeyError, TypeError) as exc:
        raise SystemExit(
            f"[seed-sources] FATAL: {spec_path} has no spec.apptainer."
            f"{{image,binds}} ({exc}). Was generate.py changed?"
        ) from exc
    if not image:
        raise SystemExit(f"[seed-sources] FATAL: empty image in {spec_path}")
    return image, binds, env


def _build_argv(
    *,
    image: str,
    binds: list[str],
    env: dict[str, str],
    clew_bin: str,
    container_paths: list[str],
    apptainer_bin: str,
    home_bind: str,
    pwd: str = "/workdir",
) -> list[str]:
    # --home (NOT --env HOME — apptainer refuses to override HOME via env):
    # importing scitex_clew initialises scitex_logging, which mkdir's
    # $HOME/.scitex/logs. Outside SAC's runtime the default HOME is the host
    # home whose ~/.scitex is a symlink to an unmounted target (broken in
    # the container) -> import fails. Point HOME at a writable throwaway dir.
    # sources.json is CWD/project-based (verified: lands in <pwd>/.scitex/
    # clew regardless of HOME), so HOME only needs to be writable.
    argv = [apptainer_bin, "exec", "--home", home_bind, "--pwd", pwd]
    for b in binds:
        argv += ["--bind", b]
    for k, v in env.items():
        argv += ["--env", f"{k}={v}"]
    argv += [
        image,
        clew_bin,
        "register-source",
        "-y",
        "--sources-path",
        f"{pwd}/.scitex/clew/sources.json",
        *container_paths,
    ]
    return argv


def _default_signed_dir() -> Path:
    # <repo>/.scitex/clew/signed. Anchored by marker search, NEVER by a
    # parent count (was `parents[4]`). See scripts/_shared/_paths.py.
    env = os.environ.get("CLEW_SIGNED_DIR")
    if env:
        return Path(env)
    return _project_root(__file__) / ".scitex" / "clew" / "signed"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    # --safe-sources / --spec are REQUIRED for the unsigned (register-source)
    # path but UNUSED in signed mode, so they default to None and are validated
    # at use.
    p.add_argument("--safe-sources", type=Path, default=None)
    p.add_argument("--capsule", required=True)
    p.add_argument("--spec", type=Path, default=None)
    p.add_argument("--workdir", type=Path, required=True)
    # SIGNED MODE (CLEW_SIGNED=1): seed a pre-signed, committed manifest +
    # signing.pub (copy, NOT re-register). See _seed_signed.py for the full
    # rationale + the block-logic it enables.
    p.add_argument(
        "--signed",
        action="store_true",
        default=os.environ.get("CLEW_SIGNED", "0") == "1",
    )
    p.add_argument("--signed-dir", type=Path, default=_default_signed_dir())
    p.add_argument("--signed-manifest", type=Path, default=None)
    p.add_argument("--signing-pub", type=Path, default=None)
    p.add_argument(
        "--input-prefix",
        default=os.environ.get("CLEW_SOURCE_INPUT_PREFIX", "/input/input"),
        help=(
            "Container prefix prepended to each input/-relative source path. "
            "Default /input/input (the for_solver capsule wraps data in an "
            "input/ subdir under the /input mount). Override to /input if a "
            "run's file_hashes shows the solver records /input/<rel>. The "
            "LOCAL fleet specs bind the capsule at /capsule instead, so the "
            "local launcher passes /capsule/input."
        ),
    )
    p.add_argument(
        "--pwd",
        default=os.environ.get("CLEW_SOURCE_PWD", "/workdir"),
        help=(
            "In-container CWD for the register-source exec. sources.json is "
            "CWD/project-based, so this MUST be the container path of the "
            "solver's workdir mount: /workdir on Spartan (default), /work "
            "for the local fleet specs (the local launcher sets "
            "CLEW_SOURCE_PWD=/work)."
        ),
    )
    p.add_argument(
        "--clew-bin",
        default=None,
        help=(
            "clew executable path INSIDE the container. If unset, resolved "
            "as: $CLEW_REGISTER_SOURCE_BIN -> <solver-venv>/bin/clew derived "
            "from the spec's SOLVER_PYTHON -> bare 'clew'. The SOLVER-VENV "
            "clew (0.11.0) is preferred for version-parity with the solver; "
            "a bare 'clew' resolves to the SIF-baked clew, which since the "
            "2026-07-07 rebuild is 0.17.0 and HAS register-source (a valid "
            "fallback when the --host-scitex-clew-src overlay is off)."
        ),
    )
    p.add_argument(
        "--apptainer-bin",
        default=os.environ.get("CLEW_APPTAINER_BIN", "apptainer"),
    )
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)

    # SIGNED MODE short-circuits the register-source path entirely: seed the
    # committed, pre-signed manifest + signing.pub (copy, not re-register).
    if args.signed:
        from _seed_signed import seed_signed

        return seed_signed(
            capsule=args.capsule,
            workdir=args.workdir,
            signed_dir=args.signed_dir,
            signed_manifest=args.signed_manifest,
            signing_pub=args.signing_pub,
        )

    # Unsigned (register-source) path — --safe-sources + --spec are required.
    if args.safe_sources is None or args.spec is None:
        raise SystemExit(
            "[seed-sources] FATAL: --safe-sources and --spec are required "
            "for the unsigned register-source path (omit only with CLEW_SIGNED"
            "=1 / --signed, which seeds a pre-signed manifest instead)."
        )

    data = _load_manifest(args.safe_sources)
    rels = _rel_paths_for_capsule(data, args.capsule)
    if rels is None:
        return 0  # zero-source capsule → seed nothing (documented skip)
    if not rels:
        raise SystemExit(
            f"[seed-sources] FATAL: {args.capsule} resolved to ZERO source "
            f"paths but is not in {_K_ZERO}. Manifest inconsistency."
        )

    container_paths = _container_paths(rels, args.input_prefix)

    # Audit trail: write the exact registered anchor list next to the
    # sources.json it will produce, so the seam is inspectable post-hoc.
    clew_dir = args.workdir / ".scitex" / "clew"
    clew_dir.mkdir(parents=True, exist_ok=True)
    manifest_out = clew_dir / "_sources_manifest.txt"
    manifest_out.write_text("\n".join(container_paths) + "\n")
    _log(
        f"{args.capsule}: {len(container_paths)} anchor(s) under "
        f"{args.input_prefix} -> {manifest_out}"
    )

    image, binds, env = _spec_mounts(args.spec)

    # Resolve the clew executable INSIDE the container. register-source
    # lives in the SOLVER-VENV clew (0.11.0) — the SAME env the solver drives
    # add_claim/verify through ($SOLVER_PYTHON) — which this helper PREFERS
    # for version-parity. A bare `clew` resolves to the SIF-baked clew, which
    # since the 2026-07-07 rebuild is 0.17.0 and HAS register-source (a valid
    # fallback now that the --host-scitex-clew-src overlay is opt-in / default
    # off). Precedence: explicit --clew-bin > env override > derive
    # <solver-venv>/bin/clew from the spec's SOLVER_PYTHON (which is
    # identity-bound into the container, so the path resolves) > bare clew.
    clew_bin = args.clew_bin or os.environ.get("CLEW_REGISTER_SOURCE_BIN")
    if not clew_bin:
        solver_python = env.get("SOLVER_PYTHON")
        if solver_python:
            clew_bin = str(Path(solver_python).with_name("clew"))
        else:
            _log(
                "WARN: spec has no SOLVER_PYTHON — falling back to bare "
                "'clew' (the SIF-baked clew, 0.17.0 with register-source "
                "since the 2026-07-07 rebuild; still prefer the solver-venv "
                "0.11.0 for version-parity — set $CLEW_SOLVER_VENV so the "
                "spec binds it)."
            )
            clew_bin = "clew"

    # Writable throwaway HOME for the register-source exec (see _build_argv).
    # Kept OUT of the /workdir project tree's visible layout under .scitex/.
    seedhome = clew_dir / "_seedhome"
    seedhome.mkdir(parents=True, exist_ok=True)
    home_bind = f"{seedhome}:/seedhome"

    cmd = _build_argv(
        image=image,
        binds=binds,
        env=env,
        clew_bin=clew_bin,
        container_paths=container_paths,
        apptainer_bin=args.apptainer_bin,
        home_bind=home_bind,
        pwd=args.pwd,
    )

    if args.dry_run:
        print(" ".join(cmd))
        return 0

    _log(
        f"{args.capsule}: register-source in-container "
        f"(image={posixpath.basename(image)}, {len(binds)} binds)"
    )
    proc = subprocess.run(cmd, env=child_env(*APPTAINER_NAMES))
    sources_json = clew_dir / "sources.json"
    if proc.returncode != 0 or not sources_json.is_file():
        raise SystemExit(
            f"[seed-sources] FATAL: in-container `{clew_bin} register-source` "
            f"failed (rc={proc.returncode}) or wrote no {sources_json}. "
            f"register-source lives in the SOLVER-VENV clew (0.11.0); ensure "
            f"$CLEW_SOLVER_VENV/bin/clew is 0.11.0 (scitex 2.30.5's dep-pin "
            f"can re-downgrade it — force `pip install clew==0.11.0 --no-deps` "
            f"into the solver-venv). Or set CLEW_SKIP_SOURCE_SEED=1 for an "
            f"intentional ungrounded/baseline run (which the scitex gate will "
            f"BLOCK)."
        )
    _log(f"{args.capsule}: wrote {sources_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
