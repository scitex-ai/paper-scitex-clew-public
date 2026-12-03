#!/usr/bin/env python3
"""Tests for scripts/cohorts/_shared/verify/render_dag.py.

stdlib unittest + real fixtures (tmp dirs, real sqlite files, fake
scitex_clew injected via sys.modules — STX-NM001 says no mocks for
the System Under Test, but injecting a real fake module to stand in
for an EXTERNAL package the SUT imports is allowed and is the only
way to drive the renderer-entry-point path without scitex_clew
installed in the test venv).

Contract under test:

  - main() always returns 0, regardless of DB / module / render
    outcome. The wrapper relies on this.
  - dag_status.txt is ALWAYS written into --out-dir with one of:
      rendered | render_failed | no_clew_module | no_db
  - DB resolution order: canonical .scitex/clew/runtime/clew.db
    first (scitex-clew ≥0.10 / fleet runtime-db convention), then
    runtime/db.sqlite, then the flat-layout clew.db / db.sqlite
    legacy names.
  - When scitex_clew has `render_dag(db, out)` and it writes a non-
    empty file, status is 'rendered' and the basename is added to
    artefacts.
  - When scitex_clew is missing, status is 'no_clew_module'.
  - When no DB exists under --capsule-rundir, status is 'no_db' and
    no render is attempted.
"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[5]
RENDER_DAG_PATH = (
    REPO_ROOT / "scripts" / "cohorts" / "_shared" / "verify" / "render_dag.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("render_dag", str(RENDER_DAG_PATH))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RENDER_DAG = _load_module()


def _make_fake_scitex_clew(
    *,
    has_render_dag: bool = True,
    writes_svg: bool = True,
    writes_png: bool = True,
    raises: type[BaseException] | None = None,
) -> types.ModuleType:
    """Construct a fake scitex_clew module for the test.

    Each test installs/removes its own fake in sys.modules to keep
    state contained.
    """
    mod = types.ModuleType("scitex_clew")
    if not has_render_dag:
        return mod

    def render_dag(db_path: str, out_path: str) -> None:
        if raises is not None:
            raise raises("test-induced failure")
        if out_path.endswith(".svg") and writes_svg:
            Path(out_path).write_bytes(b"<svg>stub</svg>")
        elif out_path.endswith(".png") and writes_png:
            Path(out_path).write_bytes(b"PNG-stub")
        else:
            # Don't write — exercises the "renderer returned without
            # writing" failure path.
            return

    mod.render_dag = render_dag  # type: ignore[attr-defined]
    return mod


class _RenderDagHarness(unittest.TestCase):
    """Real fixtures: tmp capsule-rundir + out-dir + optional DB."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.tmp = Path(self.tmpdir.name)
        self.capsule_rundir = self.tmp / "capsule-test01"
        self.capsule_rundir.mkdir()
        self.out_dir = self.capsule_rundir / "data" / "submission"
        # Clean up any sys.modules pollution from prior tests.
        sys.modules.pop("scitex_clew", None)
        self.addCleanup(lambda: sys.modules.pop("scitex_clew", None))

    def _write_db(
        self,
        *,
        layout: str = "runtime",
        size: int = 1024,
        name: str = "db.sqlite",
    ) -> Path:
        """Write a non-empty fake clew store under the conventional path.

        layout: 'runtime' or 'legacy'. name: 'clew.db' (canonical) or
        'db.sqlite' (legacy).
        """
        if layout == "runtime":
            db_dir = self.capsule_rundir / ".scitex" / "clew" / "runtime"
        elif layout == "legacy":
            db_dir = self.capsule_rundir / ".scitex" / "clew"
        else:
            raise ValueError(layout)
        # exist_ok=True so tests can write both layouts under the same
        # tmp dir (the .scitex/clew/ parent of runtime/ already exists).
        db_dir.mkdir(parents=True, exist_ok=True)
        db = db_dir / name
        db.write_bytes(b"x" * size)
        return db


class TestFindClewDb(_RenderDagHarness):
    """DB resolution order: runtime/, then legacy."""

    def test_runtime_layout_resolved(self):
        db = self._write_db(layout="runtime")
        self.assertEqual(RENDER_DAG.find_clew_db(self.capsule_rundir), db)

    def test_legacy_layout_resolved(self):
        db = self._write_db(layout="legacy")
        self.assertEqual(RENDER_DAG.find_clew_db(self.capsule_rundir), db)

    def test_runtime_preferred_over_legacy(self):
        runtime_db = self._write_db(layout="runtime")
        # Also create a legacy DB; the runtime one should win.
        self._write_db(layout="legacy")
        self.assertEqual(
            RENDER_DAG.find_clew_db(self.capsule_rundir),
            runtime_db,
        )

    def test_canonical_clew_db_resolved(self):
        db = self._write_db(layout="runtime", name="clew.db")
        self.assertEqual(RENDER_DAG.find_clew_db(self.capsule_rundir), db)

    def test_canonical_preferred_over_legacy_sqlite(self):
        canonical = self._write_db(layout="runtime", name="clew.db")
        self._write_db(layout="runtime", name="db.sqlite")
        self._write_db(layout="legacy", name="db.sqlite")
        self.assertEqual(RENDER_DAG.find_clew_db(self.capsule_rundir), canonical)

    def test_flat_clew_db_resolved(self):
        db = self._write_db(layout="legacy", name="clew.db")
        self.assertEqual(RENDER_DAG.find_clew_db(self.capsule_rundir), db)

    def test_no_db_returns_none(self):
        self.assertIsNone(RENDER_DAG.find_clew_db(self.capsule_rundir))

    def test_empty_db_treated_as_missing(self):
        db_dir = self.capsule_rundir / ".scitex" / "clew" / "runtime"
        db_dir.mkdir(parents=True)
        (db_dir / "db.sqlite").write_bytes(b"")
        # Size-0 sqlite files are treated as missing — guards against
        # "the SAC stub created the file but the capsule didn't write".
        self.assertIsNone(RENDER_DAG.find_clew_db(self.capsule_rundir))


class TestRenderDagToDir(_RenderDagHarness):
    def test_no_scitex_clew_module_returns_status(self):
        sys.modules.pop("scitex_clew", None)
        # Also block any actual install on sys.path — inject a
        # module-level sentinel that raises on import:
        import builtins

        real_import = builtins.__import__

        def block_import(name, *a, **kw):
            if name == "scitex_clew":
                raise ImportError("test-blocked")
            return real_import(name, *a, **kw)

        builtins.__import__ = block_import
        try:
            db = self._write_db(layout="runtime")
            r = RENDER_DAG.render_dag_to_dir(db, self.out_dir)
            self.assertEqual(r["status"], "no_clew_module")
            self.assertEqual(r["artefacts"], [])
        finally:
            builtins.__import__ = real_import

    def test_render_writes_svg_status_rendered(self):
        sys.modules["scitex_clew"] = _make_fake_scitex_clew(
            writes_svg=True,
            writes_png=False,
        )
        db = self._write_db(layout="runtime")
        r = RENDER_DAG.render_dag_to_dir(db, self.out_dir)
        self.assertEqual(r["status"], "rendered")
        self.assertIn("dag.svg", r["artefacts"])
        self.assertTrue((self.out_dir / "dag.svg").is_file())

    def test_render_writes_both_svg_and_png(self):
        sys.modules["scitex_clew"] = _make_fake_scitex_clew(
            writes_svg=True,
            writes_png=True,
        )
        db = self._write_db(layout="runtime")
        r = RENDER_DAG.render_dag_to_dir(db, self.out_dir)
        self.assertEqual(r["status"], "rendered")
        self.assertIn("dag.svg", r["artefacts"])
        self.assertIn("dag.png", r["artefacts"])

    def test_renderer_raises_status_render_failed(self):
        sys.modules["scitex_clew"] = _make_fake_scitex_clew(
            raises=RuntimeError,
        )
        db = self._write_db(layout="runtime")
        r = RENDER_DAG.render_dag_to_dir(db, self.out_dir)
        self.assertEqual(r["status"], "render_failed")
        self.assertIn("test-induced failure", r["message"])

    def test_renderer_no_known_entry_point(self):
        # scitex_clew imports but has none of render_dag / to_svg /
        # graph_to_svg.
        sys.modules["scitex_clew"] = _make_fake_scitex_clew(
            has_render_dag=False,
        )
        db = self._write_db(layout="runtime")
        r = RENDER_DAG.render_dag_to_dir(db, self.out_dir)
        self.assertEqual(r["status"], "render_failed")
        self.assertIn("no known render entry point", r["message"])


class TestMainCliAlwaysExitsZero(_RenderDagHarness):
    """main() must return 0 always; the wrapper depends on it."""

    def test_no_db_exits_zero_status_no_db(self):
        sys.modules["scitex_clew"] = _make_fake_scitex_clew()
        rc = RENDER_DAG.main(
            [
                "--capsule-rundir",
                str(self.capsule_rundir),
                "--out-dir",
                str(self.out_dir),
            ]
        )
        self.assertEqual(rc, 0)
        status = (self.out_dir / "dag_status.txt").read_text()
        self.assertIn("no_db", status)

    def test_success_path_exits_zero_writes_status_rendered(self):
        sys.modules["scitex_clew"] = _make_fake_scitex_clew()
        self._write_db(layout="runtime")
        rc = RENDER_DAG.main(
            [
                "--capsule-rundir",
                str(self.capsule_rundir),
                "--out-dir",
                str(self.out_dir),
            ]
        )
        self.assertEqual(rc, 0)
        status = (self.out_dir / "dag_status.txt").read_text()
        self.assertIn("rendered", status)
        self.assertTrue((self.out_dir / "dag.svg").is_file())

    def test_canonical_clew_db_renders_not_no_db(self):
        # Regression for the 27068827 false negative: the solver
        # (scitex-clew ≥0.10) wrote runtime/clew.db, but the renderer
        # only searched db.sqlite and reported no_db despite the DAG
        # store existing.
        sys.modules["scitex_clew"] = _make_fake_scitex_clew()
        self._write_db(layout="runtime", name="clew.db")
        rc = RENDER_DAG.main(
            [
                "--capsule-rundir",
                str(self.capsule_rundir),
                "--out-dir",
                str(self.out_dir),
            ]
        )
        self.assertEqual(rc, 0)
        status = (self.out_dir / "dag_status.txt").read_text()
        self.assertIn("rendered", status)
        self.assertNotIn("no_db", status)

    def test_render_failure_exits_zero_writes_status_render_failed(self):
        sys.modules["scitex_clew"] = _make_fake_scitex_clew(
            raises=RuntimeError,
        )
        self._write_db(layout="runtime")
        rc = RENDER_DAG.main(
            [
                "--capsule-rundir",
                str(self.capsule_rundir),
                "--out-dir",
                str(self.out_dir),
            ]
        )
        self.assertEqual(rc, 0)
        status = (self.out_dir / "dag_status.txt").read_text()
        self.assertIn("render_failed", status)


class TestWriteStatus(_RenderDagHarness):
    """dag_status.txt format contract."""

    def test_status_only_no_message(self):
        p = RENDER_DAG.write_status(self.out_dir, "rendered")
        self.assertTrue(p.is_file())
        self.assertEqual(p.read_text(), "rendered\n")

    def test_status_with_message(self):
        p = RENDER_DAG.write_status(self.out_dir, "render_failed", "boom")
        self.assertTrue(p.is_file())
        self.assertEqual(p.read_text(), "render_failed\nboom\n")


if __name__ == "__main__":
    unittest.main()

# EOF
