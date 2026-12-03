#!/usr/bin/env python3
"""Tests for the submission-gate emitter helpers (submission-gate PR).

Covers the pure helpers extracted from _emit.build_spec:
- _autonomous.build_autonomous_block  (DONE default vs sentinel)
- _binds.build_binds                  (order + optional binds)
- _runtime_env.resolve_runtime_and_env

stdlib unittest only (no pytest), matching test_spec_emitter.py.
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[5]
SPEC_DIR = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "spec"


def _load(name: str):
    if str(SPEC_DIR) not in sys.path:
        sys.path.insert(0, str(SPEC_DIR))
    spec = importlib.util.spec_from_file_location(name, SPEC_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


AUTO = _load("_autonomous")
BINDS = _load("_binds")
RENV = _load("_runtime_env")


class TestAutonomousBlock(unittest.TestCase):
    def test_default_is_legacy_done_token(self):
        blk = AUTO.build_autonomous_block(60)
        self.assertEqual(blk["drive_until"], "DONE")
        self.assertEqual(blk["max_turns"], 60)
        self.assertTrue(blk["enabled"])
        self.assertIn("DONE", blk["kick_text"])

    def test_submit_gate_uses_sentinel(self):
        blk = AUTO.build_autonomous_block(60, submit_gate=True)
        self.assertEqual(blk["drive_until"], AUTO.COMPLETION_SENTINEL)
        self.assertEqual(AUTO.COMPLETION_SENTINEL, "CLEW_SUBMISSION_ACCEPTED")
        self.assertNotIn("Print DONE", blk["kick_text"])
        self.assertIn("clew_submit.py", blk["kick_text"])

    def test_max_turns_none_omits_block(self):
        self.assertIsNone(AUTO.build_autonomous_block(None))
        self.assertIsNone(AUTO.build_autonomous_block(None, submit_gate=True))


class TestBinds(unittest.TestCase):
    def _paths(self, questions=None):
        return {
            "capsule": Path("/h/cap"),
            "questions": questions,
            "prompts": Path("/h/pr"),
            "workdir": Path("/h/wd"),
            "sif": Path("/h/x.sif"),
        }

    def _build(self, **over):
        kw = dict(
            paths=self._paths(),
            agent_name="clew-cohort-a-scitex-capsule-001",
            prompts_dir=Path("/h/pr"),
            workdir_example_dir=None,
            engine_url=None,
            host_sac_src=None,
            host_sac_target="T1",
            host_scitex_src=None,
            host_scitex_target="T2",
            host_scitex_clew_src=None,
            host_scitex_clew_target="T3",
        )
        kw.update(over)
        return BINDS.build_binds(**kw)

    def test_minimal_order_and_contents(self):
        b = self._build()
        self.assertEqual(b[0], "/h/cap:/input:ro")
        self.assertIn("/h/pr:/prompts:ro", b)
        self.assertIn("/h/wd:/workdir", b)
        self.assertIn("/h/wd:/h/wd:rw", b)
        self.assertIn("/h/wd/.opt-tmp:/opt/tmp:rw", b)
        # OAuth sessions target
        self.assertIn("/h/wd/sessions:/home/agent/.claude/projects:rw", b)
        # No questions bind when questions is None
        self.assertFalse(any(":/questions:ro" in x for x in b))

    def test_no_prompts_bind(self):
        b = self._build(prompts_dir=None)
        self.assertFalse(any(":/prompts:ro" in x for x in b))

    def test_opt_tmp_dir_default_is_gpfs_workdir(self):
        # Back-compat: without opt_tmp_dir the /opt/tmp source stays under
        # the workdir (GPFS in prod; the CI default).
        b = self._build()
        self.assertIn("/h/wd/.opt-tmp:/opt/tmp:rw", b)

    def test_opt_tmp_dir_override_repoints_source_node_local(self):
        # 2026-07-04 inode fix: the launcher pins a node-local base so the
        # /opt/tmp bind source is off the GPFS RUNS_DIR / inode quota.
        b = self._build(opt_tmp_dir=Path("/tmp/u-clew-opttmp/scitex-task-3/.opt-tmp"))
        self.assertIn("/tmp/u-clew-opttmp/scitex-task-3/.opt-tmp:/opt/tmp:rw", b)
        # and the old GPFS-workdir source is gone
        self.assertFalse(any("/h/wd/.opt-tmp:/opt/tmp:rw" == x for x in b))

    def test_workdir_example_and_host_overlays(self):
        b = self._build(
            workdir_example_dir=Path("/h/wde"),
            host_scitex_src=Path("/h/sx"),
            host_scitex_clew_src=Path("/h/scw"),
        )
        self.assertIn("/h/wde:/workdir-example:ro", b)
        self.assertIn("/h/sx:T2:ro", b)
        self.assertIn("/h/scw:T3:ro", b)
        # overlays come after the cohort-data binds
        self.assertGreater(b.index("/h/sx:T2:ro"), b.index("/h/wd:/workdir"))

    def test_provider_sessions_target(self):
        b = self._build(engine_url="http://q")
        self.assertTrue(
            any("/tmp/sac-clew-cohort-a-scitex-capsule-001-provider-cfg/projects"
                in x for x in b)
        )


class TestRuntimeEnv(unittest.TestCase):
    def test_default_tui_and_cap(self):
        rt, env = RENV.resolve_runtime_and_env(
            runtime="tui", engine_url=None, max_output_tokens=8192)
        self.assertEqual(rt, "tui")
        self.assertEqual(env["TMPDIR"], "/opt/tmp")
        self.assertEqual(env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"], "8192")
        self.assertNotIn("SAC_AUTO_COMPACT_TOKENS", env)

    def test_provider_switches_runtime_and_adds_compact(self):
        rt, env = RENV.resolve_runtime_and_env(
            runtime="tui", engine_url="http://q", max_output_tokens=8192)
        self.assertEqual(rt, "claude-agent-sdk")
        self.assertEqual(env["SAC_AUTO_COMPACT_TOKENS"], "90000")

    def test_no_cap_omits_key_but_keeps_tmpdir(self):
        _, env = RENV.resolve_runtime_and_env(
            runtime="tui", engine_url=None, max_output_tokens=None)
        self.assertNotIn("CLAUDE_CODE_MAX_OUTPUT_TOKENS", env)
        self.assertEqual(env["TMPDIR"], "/opt/tmp")

    def test_container_caches_redirected_under_opt_tmp(self):
        # 2026-07-04 inode fix: the apptainer env redirects every in-capsule
        # tool cache under the per-capsule /opt/tmp bind (node-local via the
        # launcher's CLEW_OPT_TMP_BASE) so the read-only /home/agent GPFS
        # home is never written and no cache hits the GPFS inode quota.
        # Unconditional (present in every mode, like TMPDIR).
        for eu, mot in ((None, 8192), ("http://q", 8192), (None, None)):
            _, env = RENV.resolve_runtime_and_env(
                runtime="tui", engine_url=eu, max_output_tokens=mot)
            self.assertEqual(env["XDG_CACHE_HOME"], "/opt/tmp/.cache")
            self.assertEqual(env["PIP_CACHE_DIR"], "/opt/tmp/.pip")
            self.assertEqual(env["UV_CACHE_DIR"], "/opt/tmp/.uv")
            self.assertEqual(env["HF_HOME"], "/opt/tmp/.hf")
            self.assertEqual(env["HUGGINGFACE_HUB_CACHE"], "/opt/tmp/.hf")
            self.assertEqual(env["TRANSFORMERS_CACHE"], "/opt/tmp/.hf")


if __name__ == "__main__":
    unittest.main()
