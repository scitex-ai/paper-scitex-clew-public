#!/usr/bin/env python3
"""Tests for scripts/cohorts/_shared/verify/emit_grounding_ledger.py.

stdlib unittest + real fixtures (tmp dirs, real claims.json / sqlite
files, a fake scitex_clew injected via sys.modules to drive the
0.14.0 grounded_claim_ids primitive path — the same allowed pattern
as test_render_dag.py: a real fake stands in for an EXTERNAL package
the SUT imports, not a mock of the SUT itself).

Contract under test:

  - main() always returns 0, regardless of ledger outcome.
  - grounding_ledger_status.txt is ALWAYS written with one of:
      ledger_written | no_ledger | error
  - claims.json resolution order: runtime/ then legacy.
  - grounded ids derive from the per-claim `grounded` flag, sorted.
  - the grounded_claim_ids(workdir=...) primitive, when present, wins
    over the claims.json fallback.
  - rescue_node_local_ledger is a no-op when the canonical ledger is
    already present, and copies a $SCITEX_CLEW_DB_PATH store onto the
    canonical path when it is not.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[5]
LEDGER_PATH = (
    REPO_ROOT
    / "scripts"
    / "cohorts"
    / "_shared"
    / "verify"
    / "emit_grounding_ledger.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "emit_grounding_ledger", str(LEDGER_PATH)
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


LEDGER = _load_module()


def _claims_doc(rows: list[dict]) -> dict:
    return {
        "_note": "test fixture",
        "schema_version": "1.4",
        "claims_count": len(rows),
        "claims": rows,
    }


def _claim(cid: str, grounded: bool, status: str = "registered") -> dict:
    return {"claim_id": cid, "status": status, "grounded": grounded}


class _Harness(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.tmp = Path(self.tmpdir.name)
        self.rundir = self.tmp / "capsule-009"
        self.rundir.mkdir()
        self.out_dir = self.rundir / "submission"
        sys.modules.pop("scitex_clew", None)
        self.addCleanup(lambda: sys.modules.pop("scitex_clew", None))
        os.environ.pop("SCITEX_CLEW_DB_PATH", None)
        self.addCleanup(lambda: os.environ.pop("SCITEX_CLEW_DB_PATH", None))

    def _write_claims(self, rows: list[dict], *, layout: str = "runtime") -> Path:
        if layout == "runtime":
            d = self.rundir / ".scitex" / "clew" / "runtime"
        elif layout == "legacy":
            d = self.rundir / ".scitex" / "clew"
        else:
            raise ValueError(layout)
        d.mkdir(parents=True, exist_ok=True)
        p = d / "claims.json"
        p.write_text(json.dumps(_claims_doc(rows)))
        return p

    def _write_db(
        self,
        *,
        layout: str = "runtime",
        size: int = 1024,
        name: str = "db.sqlite",
    ) -> Path:
        d = (
            self.rundir / ".scitex" / "clew" / "runtime"
            if layout == "runtime"
            else self.rundir / ".scitex" / "clew"
        )
        d.mkdir(parents=True, exist_ok=True)
        p = d / name
        p.write_bytes(b"x" * size)
        return p


class TestResolution(_Harness):
    def test_claims_runtime_preferred(self):
        self._write_claims([_claim("a", True)], layout="legacy")
        runtime = self._write_claims([_claim("b", True)], layout="runtime")
        self.assertEqual(LEDGER.find_clew_claims_json(self.rundir), runtime)

    def test_claims_legacy_fallback(self):
        legacy = self._write_claims([_claim("a", True)], layout="legacy")
        self.assertEqual(LEDGER.find_clew_claims_json(self.rundir), legacy)

    def test_none_when_absent(self):
        self.assertIsNone(LEDGER.find_clew_claims_json(self.rundir))
        self.assertIsNone(LEDGER.find_clew_db(self.rundir))

    def test_empty_db_treated_missing(self):
        self._write_db(size=0)
        self.assertIsNone(LEDGER.find_clew_db(self.rundir))

    def test_db_canonical_clew_db_resolved(self):
        db = self._write_db(name="clew.db")
        self.assertEqual(LEDGER.find_clew_db(self.rundir), db)

    def test_db_canonical_preferred_over_legacy_sqlite(self):
        canonical = self._write_db(name="clew.db")
        self._write_db(name="db.sqlite")
        self.assertEqual(LEDGER.find_clew_db(self.rundir), canonical)


class TestClaimsParsing(_Harness):
    def test_grounded_filter_and_sort(self):
        p = self._write_claims(
            [
                _claim("z", True),
                _claim("a", True),
                _claim("m", False),
            ]
        )
        grounded, every = LEDGER._claim_ids_from_claims_json(p)
        self.assertEqual(grounded, ["a", "z"])
        self.assertEqual(every, ["a", "m", "z"])

    def test_id_key_fallback(self):
        p = self.rundir / ".scitex" / "clew" / "runtime" / "claims.json"
        p.parent.mkdir(parents=True)
        p.write_text(json.dumps(_claims_doc([{"id": "x", "grounded": True}])))
        grounded, every = LEDGER._claim_ids_from_claims_json(p)
        self.assertEqual(grounded, ["x"])
        self.assertEqual(every, ["x"])


class TestComputeLedger(_Harness):
    def test_no_ledger_when_empty(self):
        r = LEDGER.compute_grounded_ledger(self.rundir)
        self.assertEqual(r["status"], "no_ledger")

    def test_claims_json_path(self):
        # No scitex_clew installed -> falls back to claims.json.
        import builtins

        real = builtins.__import__

        def block(name, *a, **k):
            if name == "scitex_clew":
                raise ImportError("blocked")
            return real(name, *a, **k)

        builtins.__import__ = block
        try:
            self._write_claims([_claim("q1", True), _claim("q0", False)])
            r = LEDGER.compute_grounded_ledger(self.rundir)
        finally:
            builtins.__import__ = real
        self.assertEqual(r["status"], "ledger_written")
        self.assertEqual(r["source"], "claims_json")
        self.assertEqual(r["grounded_claim_ids"], ["q1"])
        self.assertEqual(r["all_claim_ids"], ["q0", "q1"])
        self.assertEqual(r["grounded_count"], 1)
        self.assertEqual(r["claims_count"], 2)

    def test_primitive_wins_over_claims_json(self):
        fake = types.ModuleType("scitex_clew")

        def grounded_claim_ids(workdir):  # noqa: ANN001
            return ["p2", "p1"]

        fake.grounded_claim_ids = grounded_claim_ids
        sys.modules["scitex_clew"] = fake
        # claims.json disagrees; the primitive must win for grounded ids
        # while all_claim_ids still comes from claims.json.
        self._write_claims([_claim("c0", False), _claim("c1", False)])
        r = LEDGER.compute_grounded_ledger(self.rundir)
        self.assertEqual(r["source"], "grounded_claim_ids")
        self.assertEqual(r["grounded_claim_ids"], ["p1", "p2"])
        self.assertEqual(r["all_claim_ids"], ["c0", "c1"])


class TestRescue(_Harness):
    def test_noop_when_canonical_present(self):
        self._write_claims([_claim("a", True)])
        r = LEDGER.rescue_node_local_ledger(self.rundir)
        self.assertFalse(r["copied"])

    def test_copies_from_env_db_path(self):
        # A node-local store elsewhere, pointed to by SCITEX_CLEW_DB_PATH.
        node = self.tmp / "node-local"
        node.mkdir()
        (node / "db.sqlite").write_bytes(b"y" * 512)
        (node / "claims.json").write_text(json.dumps(_claims_doc([_claim("n", True)])))
        os.environ["SCITEX_CLEW_DB_PATH"] = str(node / "db.sqlite")
        r = LEDGER.rescue_node_local_ledger(self.rundir)
        self.assertTrue(r["copied"])
        # The rescue copy now lands under the canonical clew.db name.
        dest_db = self.rundir / ".scitex" / "clew" / "runtime" / "clew.db"
        dest_claims = self.rundir / ".scitex" / "clew" / "runtime" / "claims.json"
        self.assertTrue(dest_db.is_file())
        self.assertTrue(dest_claims.is_file())
        # And the ledger then derives from the rescued claims.json.
        grounded, _ = LEDGER._claim_ids_from_claims_json(dest_claims)
        self.assertEqual(grounded, ["n"])


class TestMainAlwaysExitsZero(_Harness):
    def test_no_ledger_exits_zero(self):
        rc = LEDGER.main(
            [
                "--capsule-rundir",
                str(self.rundir),
                "--out-dir",
                str(self.out_dir),
            ]
        )
        self.assertEqual(rc, 0)
        status = (self.out_dir / "grounding_ledger_status.txt").read_text()
        self.assertIn("no_ledger", status)

    def test_ledger_written_exits_zero(self):
        import builtins

        real = builtins.__import__

        def block(name, *a, **k):
            if name == "scitex_clew":
                raise ImportError("blocked")
            return real(name, *a, **k)

        builtins.__import__ = block
        try:
            self._write_claims([_claim("q0", True), _claim("q1", False)])
            rc = LEDGER.main(
                [
                    "--capsule-rundir",
                    str(self.rundir),
                    "--out-dir",
                    str(self.out_dir),
                ]
            )
        finally:
            builtins.__import__ = real
        self.assertEqual(rc, 0)
        status = (self.out_dir / "grounding_ledger_status.txt").read_text()
        self.assertIn("ledger_written", status)
        payload = json.loads((self.out_dir / "grounded_claim_ids.json").read_text())
        self.assertEqual(payload["capsule"], "capsule-009")
        self.assertEqual(payload["grounded_claim_ids"], ["q0"])
        self.assertEqual(payload["all_claim_ids"], ["q0", "q1"])
        self.assertEqual(payload["grounded_count"], 1)


if __name__ == "__main__":
    unittest.main()

# EOF
