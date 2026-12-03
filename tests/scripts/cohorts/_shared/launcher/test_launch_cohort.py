#!/usr/bin/env python3
"""Tests for scripts/cohorts/_shared/launcher/launch_cohort.py.

stdlib unittest (matches the rest of cohorts/ tests). Network is
fully mocked via the ``spawn_opener`` injection seam — no live host
listen contact during tests.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[5]
LAUNCHER_DIR = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "launcher"
SPEC_DIR = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "spec"


def _load(name: str, path: Path):
    if str(path.parent) not in sys.path:
        sys.path.insert(0, str(path.parent))
    # Also make the spec/_config module discoverable for the launcher.
    if str(SPEC_DIR) not in sys.path:
        sys.path.insert(0, str(SPEC_DIR))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


LC = _load("launch_cohort", LAUNCHER_DIR / "launch_cohort.py")


# ---------------------------------------------------------------------------
# Fake spec (mirrors generate.py --dry-run YAML stdout)
# ---------------------------------------------------------------------------

_FAKE_SPEC_YAML = """apiVersion: scitex-agent-container/v3
kind: Agent
metadata:
  labels:
    project: paper-scitex-clew
    cohort: A
    capsule: capsule-007
spec:
  apptainer:
    image: /tmp/fake.sif
    binds: []
    relaxed: false
  claude:
    model: haiku
  startup_commands:
  - command: "fake prompt"
"""


def _fake_run_factory(rc=0, stdout=None, stderr=""):
    """Build a subprocess.run replacement that returns a canned result."""

    def _fake_run(cmd, *args, **kwargs):
        return subprocess.CompletedProcess(
            args=cmd, returncode=rc, stdout=stdout or _FAKE_SPEC_YAML,
            stderr=stderr,
        )

    return _fake_run


def _fake_opener_factory(*, http_status=200, body=None):
    """Build a urlopen replacement that returns a canned HTTP response."""

    body = body if body is not None else {
        "name": "agent-x", "returncode": 0, "stdout": "", "stderr": "",
    }

    class _Resp:
        def __init__(self):
            self.status = http_status

        def read(self):
            return json.dumps(body).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def _opener(req, timeout=None):
        # Record the call so the tests can introspect.
        _opener.last_req = req
        _opener.last_body = json.loads(req.data.decode("utf-8"))
        _opener.last_headers = dict(req.headers)
        return _Resp()

    _opener.last_req = None
    _opener.last_body = None
    _opener.last_headers = None
    return _opener


def _write_capsule_list(repo_root: Path, short_slug: str, capsules: list[str]) -> None:
    """Write under ``scripts/cohorts/<short-slug>/capsules.txt``.

    ``short_slug`` is the scripts/ side dir name (``a_corebench``),
    not the data/ side ``cohort_a_corebench``. See the launcher's
    ``_scripts_dir_for``.
    """
    p = repo_root / "scripts" / "cohorts" / short_slug / "capsules.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(capsules) + "\n")


# ---------------------------------------------------------------------------
# Capsule list iteration
# ---------------------------------------------------------------------------


class TestReadCapsuleList(unittest.TestCase):

    def test_capsules_strip_blank_and_comment_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_capsule_list(
                root, "a_corebench",  # scripts/ short slug
                ["capsule-001", "", "# header", "capsule-002"],
            )
            caps = LC._read_capsule_list(root, "A")
            self.assertEqual(caps, ["capsule-001", "capsule-002"])

    def test_capsules_missing_file_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                LC._read_capsule_list(Path(tmp), "A")

    def test_empty_capsule_list_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_capsule_list(root, "a_corebench", ["# only comments"])
            with self.assertRaises(RuntimeError):
                LC._read_capsule_list(root, "A")


# ---------------------------------------------------------------------------
# render_spec — generate.py shell-out behavior
# ---------------------------------------------------------------------------


class TestRenderSpec(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        # generate.py must exist on disk for the FileNotFoundError guard
        # to NOT trigger — easiest: symlink the real one.
        (self.root / "scripts/cohorts/_shared/spec").mkdir(parents=True)
        (self.root / "scripts/cohorts/_shared/spec/generate.py").write_text(
            "# stub\n"
        )

    def test_render_spec_returns_parsed_dict(self):
        spec = LC.render_spec(
            "A", "capsule-007",
            repo_root=self.root,
            runner=_fake_run_factory(rc=0),
        )
        self.assertIsInstance(spec, dict)
        self.assertEqual(spec["apiVersion"], "scitex-agent-container/v3")
        self.assertIn("spec", spec)

    def test_render_spec_nonzero_exit_raises(self):
        with self.assertRaises(RuntimeError) as ctx:
            LC.render_spec(
                "A", "capsule-007",
                repo_root=self.root,
                runner=_fake_run_factory(rc=1, stdout="", stderr="boom"),
            )
        self.assertIn("exited 1", str(ctx.exception))

    def test_render_spec_unparseable_stdout_raises(self):
        with self.assertRaises(RuntimeError):
            LC.render_spec(
                "A", "capsule-007",
                repo_root=self.root,
                runner=_fake_run_factory(rc=0, stdout="not a yaml mapping"),
            )

    def test_render_spec_missing_generate_py_raises(self):
        (self.root / "scripts/cohorts/_shared/spec/generate.py").unlink()
        with self.assertRaises(FileNotFoundError):
            LC.render_spec(
                "A", "capsule-007",
                repo_root=self.root,
                runner=_fake_run_factory(rc=0),
            )


# ---------------------------------------------------------------------------
# post_spawn — HTTP body shape + env handling
# ---------------------------------------------------------------------------


class TestPostSpawn(unittest.TestCase):

    def test_post_body_has_name_caller_spec_overwrite(self):
        opener = _fake_opener_factory(http_status=200)
        status, body = LC.post_spawn(
            name="agent-x",
            caller="parent-y",
            spec={"hello": "world"},
            base_url="http://listen.example:7878",
            bearer="tok",
            opener=opener,
        )
        self.assertEqual(status, 200)
        sent = opener.last_body
        self.assertEqual(sent["name"], "agent-x")
        self.assertEqual(sent["caller"], "parent-y")
        self.assertEqual(sent["spec"], {"hello": "world"})
        self.assertFalse(sent["overwrite"])

    def test_post_body_omits_caller_when_none(self):
        opener = _fake_opener_factory(http_status=200)
        LC.post_spawn(
            name="agent-x", caller=None, spec={"a": 1},
            base_url="http://x", bearer="tok", opener=opener,
        )
        self.assertNotIn("caller", opener.last_body)

    def test_post_bearer_header(self):
        opener = _fake_opener_factory(http_status=200)
        LC.post_spawn(
            name="x", caller="y", spec={},
            base_url="http://x", bearer="tok-secret",
            opener=opener,
        )
        # urllib normalizes header name capitalization
        auth = opener.last_headers.get("Authorization")
        self.assertEqual(auth, "Bearer tok-secret")

    def test_post_missing_base_url_raises(self):
        opener = _fake_opener_factory(http_status=200)
        env = {k: v for k, v in os.environ.items()
               if k not in {"SAC_LISTEN_BASE_URL"}}
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaises(RuntimeError) as ctx:
                LC.post_spawn(
                    name="x", caller=None, spec={},
                    bearer="tok", opener=opener,
                )
            self.assertIn("SAC_LISTEN_BASE_URL", str(ctx.exception))

    def test_post_missing_bearer_raises(self):
        opener = _fake_opener_factory(http_status=200)
        env = {k: v for k, v in os.environ.items()
               if k not in {"SAC_LISTEN_BEARER"}}
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaises(RuntimeError) as ctx:
                LC.post_spawn(
                    name="x", caller=None, spec={},
                    base_url="http://x", opener=opener,
                )
            self.assertIn("SAC_LISTEN_BEARER", str(ctx.exception))


# ---------------------------------------------------------------------------
# launch_cohort — end-to-end (mocked subprocess + opener)
# ---------------------------------------------------------------------------


def _set_listen_env(case: unittest.TestCase) -> None:
    """Point post_spawn at a dummy listen endpoint for the test's duration.

    The opener is injected (no network), but post_spawn still requires
    SAC_LISTEN_BASE_URL / SAC_LISTEN_BEARER. Before 2026-11-18 these tests
    passed only inside an agent container that exported them, and errored
    (status "error", "transport: ...") on a plain host.
    """
    for key, value in {
        "SAC_LISTEN_BASE_URL": "http://listen.invalid",
        "SAC_LISTEN_BEARER": "test-bearer",
    }.items():
        old = os.environ.get(key)
        os.environ[key] = value
        case.addCleanup(
            (lambda k, v: os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)),
            key,
            old,
        )


class TestLaunchCohort(unittest.TestCase):

    def setUp(self):
        _set_listen_env(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "scripts/cohorts/_shared/spec").mkdir(parents=True)
        (self.root / "scripts/cohorts/_shared/spec/generate.py").write_text("#stub\n")
        _write_capsule_list(
            self.root, "a_corebench",
            ["capsule-001", "capsule-002", "capsule-003"],
        )

    def test_dry_run_renders_no_post(self):
        opener = _fake_opener_factory(http_status=500)  # would fail if hit
        out = LC.launch_cohort(
            cohort_letter="A",
            repo_root=self.root,
            dry_run=True,
            spec_runner=_fake_run_factory(rc=0),
            spawn_opener=opener,
        )
        self.assertEqual(out.n_total, 3)
        self.assertEqual(out.n_skipped, 3)
        self.assertEqual(out.n_started, 0)
        self.assertIsNone(opener.last_req,
                          "POST should NOT happen in dry-run mode")
        for row in out.rows:
            self.assertEqual(row.status, "skipped")
            self.assertIn("dry-run", (row.error or ""))

    def test_limit_caps_iteration(self):
        opener = _fake_opener_factory(http_status=200)
        out = LC.launch_cohort(
            cohort_letter="A",
            repo_root=self.root,
            limit=1,
            spec_runner=_fake_run_factory(rc=0),
            spawn_opener=opener,
            caller="parent-y",
        )
        self.assertEqual(out.n_total, 1)
        self.assertEqual(out.n_started, 1)
        self.assertEqual(out.rows[0].capsule_id, "capsule-001")
        self.assertEqual(out.rows[0].agent_name,
                         "clew-cohort-a-capsule-001")

    def test_started_status_when_http_200_rc_0(self):
        opener = _fake_opener_factory(
            http_status=200,
            body={"name": "x", "returncode": 0, "stdout": "", "stderr": ""},
        )
        out = LC.launch_cohort(
            cohort_letter="A",
            repo_root=self.root,
            spec_runner=_fake_run_factory(rc=0),
            spawn_opener=opener,
            caller="parent-y",
        )
        for row in out.rows:
            self.assertEqual(row.status, "started")
            self.assertEqual(row.http_status, 200)
            self.assertEqual(row.returncode, 0)
            self.assertIsNotNone(row.started_at)

    def test_rejected_status_when_http_200_rc_nonzero(self):
        opener = _fake_opener_factory(
            http_status=200,
            body={"name": "x", "returncode": 2, "stderr": "ACL deny"},
        )
        out = LC.launch_cohort(
            cohort_letter="A",
            repo_root=self.root,
            limit=1,
            spec_runner=_fake_run_factory(rc=0),
            spawn_opener=opener,
            caller="parent-y",
        )
        row = out.rows[0]
        self.assertEqual(row.status, "rejected")
        self.assertEqual(row.returncode, 2)
        self.assertIn("ACL deny", row.error)
        self.assertEqual(out.n_rejected, 1)

    def test_error_status_when_http_4xx(self):
        opener = _fake_opener_factory(
            http_status=403,
            body={"error": "forbidden"},
        )
        out = LC.launch_cohort(
            cohort_letter="A",
            repo_root=self.root,
            limit=1,
            spec_runner=_fake_run_factory(rc=0),
            spawn_opener=opener,
            caller="parent-y",
        )
        row = out.rows[0]
        self.assertEqual(row.status, "error")
        self.assertEqual(row.http_status, 403)
        self.assertEqual(out.n_error, 1)

    def test_render_failure_recorded_as_error_row(self):
        opener = _fake_opener_factory(http_status=200)
        out = LC.launch_cohort(
            cohort_letter="A",
            repo_root=self.root,
            limit=1,
            spec_runner=_fake_run_factory(rc=1, stdout="", stderr="boom"),
            spawn_opener=opener,
            caller="parent-y",
        )
        row = out.rows[0]
        self.assertEqual(row.status, "error")
        self.assertIn("render:", row.error)
        self.assertIsNone(opener.last_req,
                          "POST should NOT happen on render failure")

    def test_summary_counts_match_rows(self):
        # Mix outcomes by toggling the opener mid-flight via a closure.
        responses = [
            {"http": 200, "body": {"returncode": 0}},
            {"http": 200, "body": {"returncode": 1, "stderr": "x"}},
            {"http": 500, "body": {"error": "boom"}},
        ]

        class _RotOpener:
            def __init__(self):
                self.calls = 0

            def __call__(self, req, timeout=None):
                r = responses[self.calls]
                self.calls += 1

                class _R:
                    status = r["http"]

                    def read(self_inner):
                        return json.dumps(r["body"]).encode()

                    def __enter__(self_inner):
                        return self_inner

                    def __exit__(self_inner, *a):
                        return False

                return _R()

        out = LC.launch_cohort(
            cohort_letter="A",
            repo_root=self.root,
            spec_runner=_fake_run_factory(rc=0),
            spawn_opener=_RotOpener(),
            caller="parent-y",
        )
        self.assertEqual(out.n_total, 3)
        self.assertEqual(out.n_started, 1)
        self.assertEqual(out.n_rejected, 1)
        self.assertEqual(out.n_error, 1)


# ---------------------------------------------------------------------------
# Cohort-A capsule list smoke (real repo — 90 lines since bf74d4c)
# ---------------------------------------------------------------------------


class TestCohortACapsuleList(unittest.TestCase):
    """Pin the 90-capsule cohort-A list (bf74d4c populated all 90 for_solver
    capsule ids; f814491 renamed them capsule-NNN). Lives here (not under
    scripts/cohorts/a_corebench/dataset/test_mask_questions.py — that
    file has its own collection issue, see PR #68) so the cohort-A
    list invariant is testable independently."""

    def test_cohort_a_has_90_for_solver_capsules(self):
        # Skip if running outside the repo (e.g. installed-wheel layout).
        capsules_txt = REPO_ROOT / "scripts/cohorts/a_corebench/capsules.txt"
        if not capsules_txt.is_file():
            self.skipTest(f"not in a checked-out repo: {capsules_txt} absent")
        caps = LC._read_capsule_list(REPO_ROOT, "A")
        self.assertEqual(
            len(caps), 90,
            f"cohort-A capsule list drifted: expected 90, got {len(caps)}",
        )
        # All ids must match the for_solver capsule pattern (capsule-NNN).
        import re
        pat = re.compile(r"^capsule-\d{3}$")
        for cap in caps:
            self.assertRegex(cap, pat, f"malformed capsule id: {cap}")


# ---------------------------------------------------------------------------
# host_repo_root plumbing — pin that --host-repo-root reaches generate.py
# ---------------------------------------------------------------------------

class TestHostRepoRootPlumbing(unittest.TestCase):
    """Regression for the 2026-06-03 capsule-0201225 silent FATAL.

    When the launcher is given a ``host_repo_root`` distinct from
    ``repo_root``, it MUST pass ``--host-repo-root`` through to
    ``generate.py`` (the spec emitter is what actually writes the
    bind sources). Without this plumbing, the launcher emits SIF-local
    paths that FATAL the bare-host apptainer on SAC-from-SAC spawn.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "scripts/cohorts/_shared/spec").mkdir(parents=True)
        (self.root / "scripts/cohorts/_shared/spec/generate.py").write_text(
            "# stub\n"
        )

    def test_render_spec_passes_host_repo_root_to_cli(self):
        """render_spec(host_repo_root=...) adds --host-repo-root to argv."""
        seen_cmds: list[list[str]] = []

        def _capturing_runner(cmd, *args, **kwargs):
            seen_cmds.append(list(cmd))
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout=_FAKE_SPEC_YAML, stderr="",
            )

        LC.render_spec(
            "A", "capsule-007",
            repo_root=self.root,
            host_repo_root=Path("/HOST/proj/paper-scitex-clew"),
            runner=_capturing_runner,
        )
        self.assertEqual(len(seen_cmds), 1)
        cmd = seen_cmds[0]
        self.assertIn("--host-repo-root", cmd,
                      f"--host-repo-root missing from generate.py argv: {cmd}")
        i = cmd.index("--host-repo-root")
        self.assertEqual(cmd[i + 1], "/HOST/proj/paper-scitex-clew")

    def test_render_spec_omits_host_repo_root_when_none(self):
        """render_spec(host_repo_root=None) does NOT add --host-repo-root.

        Generate.py back-compat: if neither --host-repo-root nor the
        env var is set, the emitter falls back to --repo-root for
        bind sources.
        """
        seen_cmds: list[list[str]] = []

        def _capturing_runner(cmd, *args, **kwargs):
            seen_cmds.append(list(cmd))
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout=_FAKE_SPEC_YAML, stderr="",
            )

        LC.render_spec(
            "A", "capsule-007",
            repo_root=self.root,
            host_repo_root=None,
            runner=_capturing_runner,
        )
        self.assertNotIn("--host-repo-root", seen_cmds[0])

    def test_launch_cohort_plumbs_host_repo_root_through(self):
        """End-to-end: launch_cohort forwards host_repo_root to render_spec
        (which forwards it to generate.py). Pin the whole chain.
        """
        # Write a capsule list so launch_cohort has something to iterate.
        _write_capsule_list(self.root, "a_corebench", ["capsule-001"])
        seen_cmds: list[list[str]] = []

        def _capturing_runner(cmd, *args, **kwargs):
            seen_cmds.append(list(cmd))
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout=_FAKE_SPEC_YAML, stderr="",
            )

        LC.launch_cohort(
            cohort_letter="A",
            repo_root=self.root,
            host_repo_root=Path("/HOST/proj/paper-scitex-clew"),
            dry_run=True,
            spec_runner=_capturing_runner,
            caller="parent-y",
        )
        self.assertEqual(len(seen_cmds), 1)
        self.assertIn("--host-repo-root", seen_cmds[0])
        self.assertIn("/HOST/proj/paper-scitex-clew", seen_cmds[0])


# ---------------------------------------------------------------------------
# _extract_workdir_bind — helper used by the mkdir-pre-POST hygiene patch
# ---------------------------------------------------------------------------


class TestExtractWorkdirBind(unittest.TestCase):
    """Pin the workdir-bind extraction shape.

    The spec emitter writes binds as ``<host>:/<container>[:ro]``.
    Only the workdir bind is RW (no trailing ``:ro``) with target
    ``/workdir``. ``_extract_workdir_bind`` must locate it from a
    rendered spec dict, and be defensive against shape drift (return
    None rather than raising).
    """

    def _spec_with(self, binds):
        return {"spec": {"apptainer": {"binds": binds}}}

    def test_returns_workdir_from_typical_4bind_spec(self):
        spec = self._spec_with([
            "/host/repo/data/cohort_a_corebench/src/capsule-X:/capsule:ro",
            "/host/repo/data/cohort_a_corebench/questions:/questions:ro",
            "/host/repo/scripts/cohorts/_shared:/prompts:ro",
            "/host/repo/runs/cohort_a/capsule-X:/workdir",
        ])
        got = LC._extract_workdir_bind(spec)
        self.assertEqual(got, Path("/host/repo/runs/cohort_a/capsule-X"))

    def test_returns_none_when_no_workdir_bind(self):
        spec = self._spec_with([
            "/host/capsule-X:/capsule:ro",
            "/host/questions:/questions:ro",
        ])
        self.assertIsNone(LC._extract_workdir_bind(spec))

    def test_returns_none_when_binds_missing(self):
        spec: dict = {"spec": {"apptainer": {}}}
        self.assertIsNone(LC._extract_workdir_bind(spec))

    def test_returns_none_when_apptainer_missing(self):
        spec: dict = {"spec": {}}
        self.assertIsNone(LC._extract_workdir_bind(spec))

    def test_returns_none_when_spec_top_missing(self):
        self.assertIsNone(LC._extract_workdir_bind({}))

    def test_returns_none_when_binds_not_list(self):
        spec = {"spec": {"apptainer": {"binds": "oops"}}}
        self.assertIsNone(LC._extract_workdir_bind(spec))

    def test_skips_ro_targeted_workdir(self):
        """A bind with target ``/workdir`` BUT a trailing ``:ro`` is
        NOT the writeable workdir — it's a (hypothetical) read-only
        mount that happens to share the path. The emitter doesn't
        produce this shape, but if it ever did we should NOT mkdir
        an RO path; defensive."""
        spec = self._spec_with([
            "/host/elsewhere:/workdir:ro",
        ])
        self.assertIsNone(LC._extract_workdir_bind(spec))


# ---------------------------------------------------------------------------
# mkdir-pre-POST — the workdir bind source must exist on the host
# before we POST the spawn, else the host listen FATALs with
# kind=bind_unresolvable (verified 2026-06-03 via lead's diagnostic POST
# on the 48/49 silent-fail batch). This is the hygiene patch lead
# green-lit the same day.
# ---------------------------------------------------------------------------


def _yaml_spec_with_workdir(workdir_host: Path) -> str:
    """Build a fake generate.py stdout that carries a workdir bind.

    Inline YAML because the rest of these tests already do this — keeps
    the test isolated from the spec emitter so we're testing launcher
    behavior, not emitter behavior.
    """
    return (
        "apiVersion: scitex-agent-container/v3\n"
        "kind: Agent\n"
        "spec:\n"
        "  apptainer:\n"
        "    image: /tmp/fake.sif\n"
        "    binds:\n"
        f"      - {workdir_host}:/workdir\n"
        "    relaxed: false\n"
        "  claude:\n"
        "    model: haiku\n"
        "  startup_prompts:\n"
        "    - fake mission\n"
    )


class TestMkdirPrePost(unittest.TestCase):
    """Pin: the workdir host dir is created on disk before POST."""

    def setUp(self):
        _set_listen_env(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "scripts/cohorts/_shared/spec").mkdir(parents=True)
        (self.root / "scripts/cohorts/_shared/spec/generate.py").write_text(
            "#stub\n"
        )
        _write_capsule_list(
            self.root, "a_corebench", ["capsule-007"],
        )
        # The workdir we expect the launcher to mkdir. Sits under the
        # tempdir so the test cleanup wipes it; the launcher must NOT
        # have pre-created it (the whole point of the patch).
        self.workdir = self.root / "runs/cohort_a/capsule-007"
        self.assertFalse(self.workdir.exists(),
                         "test setup precondition: workdir must not pre-exist")

        # Wire a fake spec-render stdout that points at self.workdir.
        self._fake_yaml = _yaml_spec_with_workdir(self.workdir)

    def _runner(self, rc=0, stderr=""):
        def _r(cmd, *args, **kwargs):
            return subprocess.CompletedProcess(
                args=cmd, returncode=rc, stdout=self._fake_yaml, stderr=stderr,
            )
        return _r

    def test_workdir_created_on_disk_before_post(self):
        """Non-dry-run launch mkdir's the workdir bind source on disk."""
        opener = _fake_opener_factory(
            http_status=200,
            body={"name": "x", "returncode": 0, "stdout": "", "stderr": ""},
        )
        out = LC.launch_cohort(
            cohort_letter="A",
            repo_root=self.root,
            spec_runner=self._runner(),
            spawn_opener=opener,
            caller="parent-y",
        )
        self.assertEqual(out.n_total, 1)
        self.assertEqual(out.n_started, 1)
        self.assertTrue(
            self.workdir.is_dir(),
            f"workdir {self.workdir} should exist after non-dry-run launch — "
            f"the mkdir-pre-POST patch must create it",
        )

    def test_workdir_NOT_created_in_dry_run(self):
        """Dry-run skips POST AND skips the mkdir (no side effects on disk).

        The whole point of dry-run is "render every spec, touch nothing".
        Auto-creating the workdir even in dry-run would be a silent
        side-effect operators don't expect.
        """
        opener = _fake_opener_factory(http_status=500)  # would fail if hit
        out = LC.launch_cohort(
            cohort_letter="A",
            repo_root=self.root,
            dry_run=True,
            spec_runner=self._runner(),
            spawn_opener=opener,
            caller="parent-y",
        )
        self.assertEqual(out.n_skipped, 1)
        self.assertFalse(
            self.workdir.exists(),
            f"workdir {self.workdir} should NOT exist after dry-run — "
            f"dry-run must not touch disk",
        )

    def test_existing_workdir_is_idempotent(self):
        """If the workdir already exists, mkdir(exist_ok=True) is a no-op
        and the launch still proceeds. Models the operator re-running
        the launcher against a previously-prepared runs dir.
        """
        self.workdir.mkdir(parents=True)
        (self.workdir / "marker.txt").write_text("pre-existing")
        opener = _fake_opener_factory(http_status=200)
        out = LC.launch_cohort(
            cohort_letter="A",
            repo_root=self.root,
            spec_runner=self._runner(),
            spawn_opener=opener,
            caller="parent-y",
        )
        self.assertEqual(out.n_started, 1)
        # Existing contents preserved (mkdir didn't blow away the dir).
        self.assertTrue((self.workdir / "marker.txt").is_file())

    def test_render_failure_does_not_create_workdir(self):
        """If render_spec fails the row goes to ``error`` and we never
        reach the mkdir / POST stage. The workdir must not be created
        as a side effect of a failed render.
        """
        opener = _fake_opener_factory(http_status=200)
        out = LC.launch_cohort(
            cohort_letter="A",
            repo_root=self.root,
            spec_runner=self._runner(rc=1, stderr="boom"),
            spawn_opener=opener,
            caller="parent-y",
        )
        self.assertEqual(out.n_error, 1)
        self.assertFalse(
            self.workdir.exists(),
            "workdir must not be created when render fails",
        )


if __name__ == "__main__":
    unittest.main()

# EOF
