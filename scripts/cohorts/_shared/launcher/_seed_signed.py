#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: scripts/cohorts/_shared/launcher/_seed_signed.py
"""SIGNED-MODE seeding for the per-capsule clew SOURCE ANCHORS.

WHY A SEPARATE MODE (read before editing)
-----------------------------------------
The default (unsigned) path in ``_seed_sources.py`` runs ``clew register-source``
INSIDE the capsule container per-run. That is fine for an integrity-trusting
run, but ``register_source`` (in scitex_clew) **DROPS any signature** — it
rewrites ``sources.json`` with ``signature: null`` every time. So a run that
re-registers can never carry a *signed* manifest, and the clew signing gate
(``clew>=0.15``) treats an unsigned manifest under an enforcing ``signing.pub``
as UNTRUSTED → it grounds NOTHING → the whole capsule BLOCKS.

SIGNED MODE (gated on ``CLEW_SIGNED=1``) instead SEEDS a pre-signed, committed
manifest: it COPIES ``<signed-dir>/<capsule>.sources.json`` +
``<signed-dir>/signing.pub`` into ``<workdir>/.scitex/clew/signed/`` and does
NOT run register-source. The committed manifest was signed ONCE on the host with
the operator's off-tree private key (``clew sign``); its anchor path is ALREADY
the container path (``/input/input/<rel>``) the solver's ``stx.io.load`` records
(baked in at signing time). So signed mode needs no container exec, no
solver-venv clew, and no re-registration — a pure, deterministic file copy.

THE BLOCK-LOGIC THIS ENABLES (clew 0.15+ signed enforcement)
------------------------------------------------------------
With ``signed/signing.pub`` seeded, the in-container gate has signing ENFORCED
(``SourcesManifest.signing_enforced``). Then:
  (a) solver fabricates iris + register-source's it -> register-source REWRITES
      signed/sources.json with signature=null -> signature invalid ->
      ``manifest.trusted`` False -> ``anchor_paths()`` empty -> is_grounded()
      returns False for EVERY claim -> BLOCK.
  (b) solver loads iris UNREGISTERED -> the signed manifest still anchors only
      cars2.csv; the iris chain reaches no registered anchor -> unsourced ->
      BLOCK.
  (c) solver loads the signed cars2.csv -> its chain reaches the trusted
      ``/input/input/data/cars2.csv`` anchor (path + sha256 match) ->
      is_grounded() True -> PASS.
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path


def _log(msg: str) -> None:
    print(f"[seed-sources] {msg}", file=sys.stderr, flush=True)


def verify_signed_manifest(manifest_path: Path, pub_path: Path) -> bool | None:
    """Best-effort local signature check of a signed manifest.

    Returns ``True`` (valid) / ``False`` (present-but-invalid) / ``None`` (could
    not verify here — python-cryptography / the scitex_clew signing module is
    unavailable in the launcher python). ``None`` is NOT fatal: the in-container
    gate re-verifies against the seeded ``signing.pub`` and fails CLOSED there.
    We fail LOUD only when verification RUNS and the signature is INVALID (a
    tampered/mis-signed manifest must never reach a run).
    """
    try:
        from scitex_clew._sources._signing import (  # type: ignore
            is_signed,
            verify_manifest,
        )
    except Exception:  # noqa: BLE001 - fall back to a vendored verify
        return _verify_vendored(manifest_path, pub_path)
    try:
        raw = json.loads(manifest_path.read_text())
        if not is_signed(raw):
            return False
        return bool(verify_manifest(raw, pub_path.read_bytes()))
    except Exception as exc:  # noqa: BLE001
        _log(f"WARN: could not verify seeded signature locally ({exc}).")
        return None


def _verify_vendored(manifest_path: Path, pub_path: Path) -> bool | None:
    """Verify with python-cryptography directly (canonical form re-implemented).

    Mirrors ``scitex_clew._sources._signing.canonical_bytes``: pretty-JSON of
    the manifest MINUS ``signature`` with ``indent=2, sort_keys=True,
    ensure_ascii=False`` and no trailing newline. Keep in sync with clew.
    """
    try:
        from cryptography.hazmat.primitives import serialization
    except Exception:  # noqa: BLE001 - crypto absent in launcher python
        return None
    try:
        raw = json.loads(manifest_path.read_text())
    except Exception as exc:  # noqa: BLE001
        _log(f"WARN: seeded manifest is not readable JSON ({exc}).")
        return None
    sig = raw.get("signature")
    if not isinstance(sig, dict) or sig.get("algo") != "ed25519":
        return False
    payload = {k: v for k, v in raw.items() if k != "signature"}
    canonical = json.dumps(
        payload, indent=2, sort_keys=True, ensure_ascii=False
    ).encode("utf-8")
    try:
        public = serialization.load_pem_public_key(pub_path.read_bytes())
        public.verify(base64.b64decode(sig["sig"]), canonical)
        return True
    except Exception:  # noqa: BLE001
        return False


def seed_signed(
    *,
    capsule: str,
    workdir: Path,
    signed_dir: Path,
    signed_manifest: Path | None = None,
    signing_pub: Path | None = None,
) -> int:
    """Seed a pre-signed manifest + signing.pub into the run's workdir.

    Copies the committed signed manifest and public key into
    ``<workdir>/.scitex/clew/signed/{sources.json,signing.pub}`` (the tier-3
    location the gate prefers). Fails LOUD if either is missing (CLEW_SIGNED=1
    was requested) or if the manifest fails a runnable local signature check.
    """
    manifest_src = signed_manifest or (signed_dir / f"{capsule}.sources.json")
    pub_src = signing_pub or (signed_dir / "signing.pub")

    if not manifest_src.is_file():
        raise SystemExit(
            f"[seed-sources] FATAL: CLEW_SIGNED=1 but no pre-signed manifest "
            f"for {capsule} at {manifest_src}. Sign it on the host with the "
            f"operator's key (`clew sign`) and commit it, or unset CLEW_SIGNED "
            f"to use the (unsigned) per-run register-source path."
        )
    if not pub_src.is_file():
        raise SystemExit(
            f"[seed-sources] FATAL: CLEW_SIGNED=1 but no signing.pub at "
            f"{pub_src}. Commit the public key so the in-container gate can "
            f"verify the seeded manifest's signature."
        )

    valid = verify_signed_manifest(manifest_src, pub_src)
    if valid is False:
        raise SystemExit(
            f"[seed-sources] FATAL: {manifest_src} FAILS signature "
            f"verification against {pub_src} (tampered or wrong key). Refusing "
            f"to seed an untrusted manifest — re-sign with the operator's key."
        )
    if valid is None:
        _log(
            f"{capsule}: seeding signed manifest WITHOUT a local pre-check "
            f"(crypto unavailable in the launcher python); the in-container "
            f"gate re-verifies against signing.pub and fails CLOSED if invalid."
        )

    dest = workdir / ".scitex" / "clew" / "signed"
    dest.mkdir(parents=True, exist_ok=True)
    _copy(manifest_src, dest / "sources.json")
    _copy(pub_src, dest / "signing.pub")

    try:
        anchors = [
            e.get("path", "?")
            for e in json.loads((dest / "sources.json").read_text()).get(
                "sources", []
            )
        ]
    except Exception:  # noqa: BLE001
        anchors = []
    (dest / "_sources_manifest.txt").write_text("\n".join(anchors) + "\n")
    _log(
        f"{capsule}: SIGNED-mode seed -> {dest}/sources.json (+ signing.pub), "
        f"{len(anchors)} anchor(s), "
        f"local-verify={'ok' if valid else 'deferred-to-gate'}."
    )
    return 0


def _copy(src: Path, dst: Path) -> None:
    import shutil

    shutil.copyfile(src, dst)


# EOF
