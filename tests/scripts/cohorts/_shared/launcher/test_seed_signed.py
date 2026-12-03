"""Tests for ``scripts/cohorts/_shared/launcher/_seed_signed.py``.

Signed-mode source-anchor seeding: instead of running ``clew register-source``
per-run (which DROPS any signature), signed mode COPIES a pre-signed, committed
``<capsule>.sources.json`` + ``signing.pub`` into the run's workdir so the
in-container gate (clew>=0.15) enforces the Ed25519 signature. These tests
exercise the copy + the fail-loud guards on a hand-built signed manifest using
python-cryptography directly (the same canonical form clew signs over) — no
network, no container, no Spartan.

Real-collaborator policy (STX-NM002): no ``monkeypatch`` of internals; the seed
helper takes explicit ``signed_dir`` / ``signed_manifest`` / ``signing_pub``
args so tests drive it without patching.
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import pytest

_LAUNCHER_DIR = (
    Path(__file__).resolve().parents[5]
    / "scripts"
    / "cohorts"
    / "_shared"
    / "launcher"
)
if str(_LAUNCHER_DIR) not in sys.path:
    sys.path.insert(0, str(_LAUNCHER_DIR))

import _seed_signed as SS  # noqa: E402

crypto = pytest.importorskip(
    "cryptography", reason="signed-mode seeding needs python-cryptography"
)
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import (  # noqa: E402
    Ed25519PrivateKey,
)


def _canonical(manifest: dict) -> bytes:
    payload = {k: v for k, v in manifest.items() if k != "signature"}
    return json.dumps(
        payload, indent=2, sort_keys=True, ensure_ascii=False
    ).encode("utf-8")


def _make_signed_dir(tmp_path: Path, *, sign: bool = True) -> Path:
    """Build <signed_dir>/{capsule-009.sources.json, signing.pub}.

    When ``sign`` is False the manifest is written UNSIGNED (signature=null) to
    exercise the untrusted-manifest guard.
    """
    signed_dir = tmp_path / "committed" / "signed"
    signed_dir.mkdir(parents=True)

    priv = Ed25519PrivateKey.generate()
    pub_pem = priv.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    (signed_dir / "signing.pub").write_bytes(pub_pem)

    manifest = {
        "schema": "sources-1.0",
        "sources": [
            {"path": "/input/input/data/cars2.csv", "sha256": "0" * 64}
        ],
        "signature": None,
    }
    if sign:
        sig = priv.sign(_canonical(manifest))
        manifest["signature"] = {
            "algo": "ed25519",
            "sig": base64.b64encode(sig).decode("ascii"),
        }
    (signed_dir / "capsule-009.sources.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False)
    )
    return signed_dir


def test_seed_signed_copies_manifest_and_pub(tmp_path):
    """Happy path: a valid signed manifest is copied into the workdir."""
    signed_dir = _make_signed_dir(tmp_path)
    workdir = tmp_path / "run"
    workdir.mkdir()

    rc = SS.seed_signed(
        capsule="capsule-009", workdir=workdir, signed_dir=signed_dir
    )
    assert rc == 0

    dest = workdir / ".scitex" / "clew" / "signed"
    assert (dest / "sources.json").is_file()
    assert (dest / "signing.pub").is_file()
    # The copied manifest is byte-identical to the committed one.
    assert (dest / "sources.json").read_text() == (
        signed_dir / "capsule-009.sources.json"
    ).read_text()
    # Audit trail records the container-namespace anchor.
    audit = (dest / "_sources_manifest.txt").read_text()
    assert "/input/input/data/cars2.csv" in audit


def test_seed_signed_verifies_locally(tmp_path):
    """A validly-signed manifest passes the local pre-check."""
    signed_dir = _make_signed_dir(tmp_path)
    manifest = signed_dir / "capsule-009.sources.json"
    pub = signed_dir / "signing.pub"
    assert SS.verify_signed_manifest(manifest, pub) is True


def test_seed_signed_rejects_tampered_manifest(tmp_path):
    """A signed manifest edited after signing FAILS verify -> FATAL, no seed."""
    signed_dir = _make_signed_dir(tmp_path)
    manifest = signed_dir / "capsule-009.sources.json"
    raw = json.loads(manifest.read_text())
    # Tamper the anchor hash AFTER signing — signature no longer matches.
    raw["sources"][0]["sha256"] = "f" * 64
    manifest.write_text(json.dumps(raw, indent=2, sort_keys=True))

    assert SS.verify_signed_manifest(manifest, signed_dir / "signing.pub") is False

    workdir = tmp_path / "run"
    workdir.mkdir()
    with pytest.raises(SystemExit, match="FAILS signature"):
        SS.seed_signed(
            capsule="capsule-009", workdir=workdir, signed_dir=signed_dir
        )
    # Nothing was seeded.
    assert not (workdir / ".scitex" / "clew" / "signed" / "sources.json").exists()


def test_seed_signed_rejects_unsigned_manifest(tmp_path):
    """An UNSIGNED manifest under signed mode is refused (would be untrusted)."""
    signed_dir = _make_signed_dir(tmp_path, sign=False)
    manifest = signed_dir / "capsule-009.sources.json"
    assert SS.verify_signed_manifest(manifest, signed_dir / "signing.pub") is False

    workdir = tmp_path / "run"
    workdir.mkdir()
    with pytest.raises(SystemExit):
        SS.seed_signed(
            capsule="capsule-009", workdir=workdir, signed_dir=signed_dir
        )


def test_seed_signed_missing_manifest_is_fatal(tmp_path):
    """CLEW_SIGNED=1 but no committed manifest for the capsule -> FATAL."""
    signed_dir = tmp_path / "empty_signed"
    signed_dir.mkdir()
    (signed_dir / "signing.pub").write_bytes(b"x")  # pub present, manifest absent
    workdir = tmp_path / "run"
    workdir.mkdir()
    with pytest.raises(SystemExit, match="no pre-signed manifest"):
        SS.seed_signed(
            capsule="capsule-009", workdir=workdir, signed_dir=signed_dir
        )


def test_seed_signed_missing_pub_is_fatal(tmp_path):
    """CLEW_SIGNED=1 but no signing.pub -> FATAL (gate could not verify)."""
    signed_dir = _make_signed_dir(tmp_path)
    (signed_dir / "signing.pub").unlink()
    workdir = tmp_path / "run"
    workdir.mkdir()
    with pytest.raises(SystemExit, match="no signing.pub"):
        SS.seed_signed(
            capsule="capsule-009", workdir=workdir, signed_dir=signed_dir
        )
