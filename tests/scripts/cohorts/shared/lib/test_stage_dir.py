#!/usr/bin/env python3
"""Tests for scripts/cohorts/shared/lib/stage_dir.sh.

Exercises the shared off-volume staging helper. stdlib-only.

Run via:
    python -m unittest tests.scripts.cohorts.shared.lib.test_stage_dir
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from scripts._shared._subenv import child_env

THIS = Path(__file__).resolve()
REPO_ROOT = THIS.parents[5]
STAGE_SH = REPO_ROOT / "scripts" / "cohorts" / "shared" / "lib" / "stage_dir.sh"


def _sh(script: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", "-c", script],
        capture_output=True, text=True,
        env=env if env is not None else child_env(),
    )


class TestStageScriptExists(unittest.TestCase):

    def test_stage_script_exists(self):
        self.assertTrue(STAGE_SH.is_file(), f"missing {STAGE_SH}")

    def test_stage_script_starts_with_bash_shebang(self):
        first = STAGE_SH.read_text().splitlines()[0]
        self.assertTrue(first.startswith("#!/bin/bash"), first)


class TestStageDirBehavior(unittest.TestCase):

    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp(prefix="stage-dir-test-"))
        self.stage_root = self.tmpdir / "stage"
        self.link = self.tmpdir / "work" / "link"
        self.link.parent.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _run_stage(self, slug, rel, link, *, stage_root=None):
        env = child_env()
        if stage_root is None:
            env["COHORT_DATA_STAGE_ROOT"] = str(self.stage_root)
        else:
            env["COHORT_DATA_STAGE_ROOT"] = stage_root
        return _sh(
            f'. "{STAGE_SH}" && stage_dir "{slug}" "{rel}" "{link}"',
            env=env,
        )

    def test_fresh_creates_symlink(self):
        r = self._run_stage("cohort_x_test", "subdir", str(self.link))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.link.is_symlink())
        expected = self.stage_root / "cohort_x_test" / "subdir"
        self.assertEqual(os.readlink(self.link), str(expected))
        self.assertTrue(expected.is_dir())

    def test_already_linked_no_op(self):
        # First call creates symlink.
        r1 = self._run_stage("cohort_x_test", "subdir", str(self.link))
        self.assertEqual(r1.returncode, 0)
        # Second call: must be a no-op and log "already linked".
        r2 = self._run_stage("cohort_x_test", "subdir", str(self.link))
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("already linked", r2.stdout)

    def test_wrong_existing_symlink_errors(self):
        # Pre-create a symlink to a DIFFERENT target.
        other = self.tmpdir / "other"
        other.mkdir()
        os.symlink(str(other), str(self.link))
        r = self._run_stage("cohort_x_test", "subdir", str(self.link))
        self.assertNotEqual(r.returncode, 0)
        msg = r.stderr + r.stdout
        self.assertIn("already symlinks to", msg)

    def test_existing_local_dir_migrated(self):
        # Pre-create a real dir at link with some content.
        self.link.mkdir()
        (self.link / "file1.txt").write_text("hello")
        (self.link / "subdir").mkdir()
        (self.link / "subdir" / "file2.txt").write_text("world")

        r = self._run_stage("cohort_x_test", "subdir", str(self.link))
        self.assertEqual(r.returncode, 0, r.stderr)
        # link is now a symlink
        self.assertTrue(self.link.is_symlink())
        # content was migrated to stage
        stage_target = self.stage_root / "cohort_x_test" / "subdir"
        self.assertTrue((stage_target / "file1.txt").is_file())
        self.assertEqual((stage_target / "file1.txt").read_text(), "hello")
        self.assertEqual((stage_target / "subdir" / "file2.txt").read_text(), "world")

    def test_empty_stage_root_is_noop(self):
        """COHORT_DATA_STAGE_ROOT="" disables staging — no symlink created."""
        r = self._run_stage("cohort_x_test", "subdir", str(self.link),
                            stage_root="")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.link.exists())
        self.assertFalse(self.link.is_symlink())

    def test_unset_stage_root_uses_default(self):
        """If COHORT_DATA_STAGE_ROOT is unset entirely, the helper uses
        the baked-in Spartan bm043 default /data/projects/punim2354."""
        env = child_env()
        r = _sh(
            f'. "{STAGE_SH}" && echo "$COHORT_DATA_STAGE_ROOT"',
            env=env,
        )
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "/data/projects/punim2354")

    def test_missing_args_errors(self):
        env = child_env(extra={"COHORT_DATA_STAGE_ROOT": str(self.stage_root)})
        r = _sh(f'. "{STAGE_SH}" && stage_dir', env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("usage", (r.stderr + r.stdout).lower())


if __name__ == "__main__":
    unittest.main()

# EOF
