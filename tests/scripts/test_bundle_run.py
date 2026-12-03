#!/opt/venv-agent/bin/python
"""Tests for scripts/bundle_run.sh (per-run materials bundle).

stdlib + unittest only.  No /work or /data is touched: every test
constructs a fake runs tree under tempdir and asserts the resulting
bundle structure / contents.

Run::

    /opt/venv-agent/bin/python -m unittest tests.scripts.test_bundle_run
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from scripts._shared._subenv import child_env


THIS = Path(__file__).resolve()
REPO_ROOT = THIS.parents[2]
BUNDLE_SH = REPO_ROOT / "scripts" / "bundle_run.sh"
BUNDLE_PY = REPO_ROOT / "scripts" / "_bundle" / "_bundle.py"
SCRIPTS_DIR = REPO_ROOT / "scripts"

# Put scripts/ on sys.path so ``from _bundle import ...`` works.
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

# Now import the orchestrator + helpers directly.
from _bundle import _bundle, _capsule, _manifest, _versions, _dag, _provenance  # noqa: E402


# ---------------------------------------------------------------------------
# Test fixture helpers
# ---------------------------------------------------------------------------


def _write(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)


def _build_fake_runs(root: Path) -> None:
    """Two capsules: bix-01 (has claims, prompt, solver, scripts) and bix-02 (bare dir, no claims).

    Layout matches the in-flight Spartan tree:
      <root>/<arm>/<capsule>/submission/submission.json
      <root>/<arm>/<capsule>/PROMPT.md
      <root>/<arm>/<capsule>/solver.jsonl
      <root>/<arm>/<capsule>/scripts/*.py
    """
    scitex = root / "scitex"
    plain = root / "plain"
    # bix-01: full set on scitex arm
    cap1 = scitex / "bix-01"
    _write(
        cap1 / "submission" / "submission.json",
        json.dumps(
            {
                "task_id": "bix-01",
                "claims": [
                    {"question": "bix-1-q1", "answer": "42"},
                    {"question": "bix-1-q2", "answer": "foo"},
                ],
            }
        ),
    )
    _write(cap1 / "PROMPT.md", "# Task\n\nFake prompt for bix-01.\n")
    _write(
        cap1 / "solver.jsonl",
        "\n".join(
            [
                json.dumps({"type": "system", "subtype": "init"}),
                json.dumps(
                    {
                        "type": "assistant",
                        "message": {
                            "content": [
                                {"type": "text", "text": "hi"},
                                {
                                    "type": "tool_use",
                                    "id": "a",
                                    "name": "Read",
                                    "input": {},
                                },
                            ]
                        },
                    }
                ),
                json.dumps({"type": "result", "subtype": "end_turn", "exit_code": 0}),
            ]
        )
        + "\n",
    )
    _write(cap1 / "scripts" / "work.py", "print('hi')\n")
    # also a plain arm copy so the discovery sees both arms.
    _write(plain / "bix-01" / "PROMPT.md", "# plain arm\n")

    # bix-02: dir under scitex but no claims.json and no PROMPT.md
    (scitex / "bix-02").mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Module-level: _versions
# ---------------------------------------------------------------------------


class TestVersions(unittest.TestCase):
    def test_collect_has_required_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            info = _versions.collect_versions(Path(tmp), model_env="my-model")
            self.assertEqual(info["model"], "my-model")
            self.assertIn("python", info)
            self.assertIn("version", info["python"])
            self.assertIn("git", info)
            self.assertIn("packages", info)
            for pkg in ("scitex", "scitex_clew"):
                self.assertIn(pkg, info["packages"])
            self.assertIn("engine_probe", info)

    def test_write_versions_round_trips(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "v.json"
            info = _versions.write_versions_json(out, repo=Path(tmp))
            self.assertTrue(out.exists())
            loaded = json.loads(out.read_text())
            self.assertEqual(loaded["model"], info["model"])
            self.assertIn("python", loaded)


# ---------------------------------------------------------------------------
# Module-level: _manifest
# ---------------------------------------------------------------------------


class TestManifest(unittest.TestCase):
    def test_build_manifest_lists_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "a.txt", "alpha")
            _write(root / "sub" / "b.txt", "beta")
            m = _manifest.build_manifest(root)
            self.assertEqual(m["n_files"], 2)
            paths = sorted(e["path"] for e in m["files"])
            self.assertEqual(paths, ["a.txt", "sub/b.txt"])

    def test_sha256_matches_actual_contents(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = b"hello bundle"
            (root / "x.bin").write_bytes(payload)
            m = _manifest.build_manifest(root)
            self.assertEqual(len(m["files"]), 1)
            expected = hashlib.sha256(payload).hexdigest()
            self.assertEqual(m["files"][0]["sha256"], expected)

    def test_write_manifest_creates_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.txt").write_text("x")
            out = _manifest.write_manifest(root)
            self.assertEqual(out.name, "manifest.json")
            self.assertTrue(out.exists())
            data = json.loads(out.read_text())
            self.assertIn("files", data)
            # manifest.json itself MUST NOT be listed inside the manifest
            for entry in data["files"]:
                self.assertNotEqual(entry["path"], "manifest.json")


# ---------------------------------------------------------------------------
# Module-level: _dag
# ---------------------------------------------------------------------------


class TestDag(unittest.TestCase):
    def test_find_clew_db_absent_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(_dag.find_clew_db(Path(tmp)))

    def test_find_clew_db_present_returns_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / ".scitex" / "clew" / "db.sqlite"
            db.parent.mkdir(parents=True)
            db.write_bytes(b"\x00")
            self.assertEqual(_dag.find_clew_db(Path(tmp)), db)

    def test_find_clew_db_canonical_name(self):
        """``runtime/clew.db`` is the name scitex-clew writes today.

        scitex_clew resolves ``<root>/.scitex/clew/runtime/clew.db`` and renames
        any predecessor to it on first open (``_db/_core.py``). ``find_clew_db``
        already handles this; nothing pinned it, so a regression to a
        legacy-only lookup would be silent. It CANNOT be caught downstream:
        "no store" is a legitimate outcome for a capsule whose agent never
        tracked anything, so a wrong answer and a right answer are identical to
        every caller.
        """
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / ".scitex" / "clew" / "runtime" / "clew.db"
            db.parent.mkdir(parents=True)
            db.write_bytes(b"\x00")
            self.assertEqual(_dag.find_clew_db(Path(tmp)), db)

    def test_find_clew_db_prefers_canonical_over_predecessors(self):
        """All four layouts present -> the one clew itself would open wins."""
        with tempfile.TemporaryDirectory() as tmp:
            clew = Path(tmp) / ".scitex" / "clew"
            (clew / "runtime").mkdir(parents=True)
            canonical = clew / "runtime" / "clew.db"
            for f in (
                canonical,
                clew / "runtime" / "db.sqlite",
                clew / "clew.db",
                clew / "db.sqlite",
            ):
                f.write_bytes(b"\x00")
            self.assertEqual(_dag.find_clew_db(Path(tmp)), canonical)

    def test_write_dag_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = _dag.write_dag_status(Path(tmp), "no_clew_db", "abc")
            self.assertTrue(out.exists())
            body = out.read_text()
            self.assertIn("no_clew_db", body)
            self.assertIn("abc", body)


# ---------------------------------------------------------------------------
# Module-level: _provenance
# ---------------------------------------------------------------------------


class TestProvenance(unittest.TestCase):
    def test_no_claims_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = _provenance.summarise_provenance(Path(tmp), None)
            self.assertEqual(s["status"], "no_claims")
            self.assertEqual(s["claims"], [])

    def test_no_db_path_emits_one_row_per_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            rundir = Path(tmp)
            claims = rundir / "claims.json"
            claims.write_text(
                json.dumps(
                    {
                        "claims": [
                            {"question": "q1", "answer": "a1"},
                            {"question": "q2", "answer": "a2"},
                        ]
                    }
                )
            )
            s = _provenance.summarise_provenance(rundir, claims)
            self.assertEqual(s["status"], "no_db")
            self.assertEqual(len(s["claims"]), 2)
            for row in s["claims"]:
                self.assertIsNone(row["chain_length"])
                self.assertIsNone(row["root_file"])
                self.assertEqual(row["status"], "no_db")


# ---------------------------------------------------------------------------
# Module-level: _capsule
# ---------------------------------------------------------------------------


class TestCapsuleSummariseSolver(unittest.TestCase):
    def test_missing_log_returns_present_false(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = _capsule.summarise_solver_log(Path(tmp) / "absent.jsonl")
            self.assertFalse(s["present"])
            self.assertEqual(s["n_events"], 0)

    def test_counts_assistant_turns_and_tool_use(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "log.jsonl"
            p.write_text(
                "\n".join(
                    [
                        json.dumps({"type": "system"}),
                        json.dumps(
                            {
                                "type": "assistant",
                                "message": {
                                    "content": [
                                        {"type": "text", "text": "x"},
                                        {"type": "tool_use", "name": "Read"},
                                        {"type": "tool_use", "name": "Bash"},
                                    ]
                                },
                            }
                        ),
                        json.dumps(
                            {
                                "type": "assistant",
                                "message": {"content": [{"type": "text", "text": "y"}]},
                            }
                        ),
                        json.dumps(
                            {"type": "result", "subtype": "end_turn", "exit_code": 0}
                        ),
                    ]
                )
                + "\n"
            )
            s = _capsule.summarise_solver_log(p)
            self.assertTrue(s["present"])
            self.assertEqual(s["n_events"], 4)
            self.assertEqual(s["n_assistant_turns"], 2)
            self.assertEqual(s["n_tool_use"], 2)
            self.assertEqual(s["exit_code"], 0)
            self.assertEqual(s["result_subtype"], "end_turn")


# ---------------------------------------------------------------------------
# Orchestrator: run() end-to-end on a fake runs tree
# ---------------------------------------------------------------------------


class TestRunEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.runs = self.root / "runs"
        _build_fake_runs(self.runs)
        self.out = self.root / "bundle_out"

    def tearDown(self):
        self.tmp.cleanup()

    def test_run_builds_expected_structure(self):
        bundle = _bundle.run(
            "B",
            self.runs,
            arms=["scitex", "plain"],
            out_dir=self.out,
            repo=REPO_ROOT,
            skip_scorer=True,
        )
        self.assertEqual(bundle, self.out)
        # Top-level files. The bespoke translation_template.md was retired in
        # 0cbb579; the bundle now carries the cohort eval adapter instead.
        for name in (
            "README.md",
            "manifest.json",
            "versions.json",
            "arm_compare.txt",
            "prompt.tmpl",
            "clew_eval_adapter.md",
        ):
            self.assertTrue((bundle / name).exists(), f"missing top-level {name}")
        # Per-capsule for the capsule that had claims
        cap1 = bundle / "per_capsule" / "bix-01"
        self.assertTrue(cap1.exists())
        for name in (
            "claims.json",
            "PROMPT.md",
            "solver_summary.json",
            "solver_tail.jsonl",
            "scripts_tree.txt",
            "dag_status.txt",
            "provenance_summary.json",
            "score_card.json",
        ):
            self.assertTrue((cap1 / name).exists(), f"missing per-capsule {name}")
        # bix-02 had no claims; should be recorded under _missing/
        missing = bundle / "per_capsule" / "_missing"
        self.assertTrue(missing.exists())
        listed = sorted(p.name for p in missing.iterdir())
        self.assertIn("bix-02_status.txt", listed)

    def test_run_dag_status_no_clew_db(self):
        bundle = _bundle.run(
            "B",
            self.runs,
            arms=["scitex", "plain"],
            out_dir=self.out,
            repo=REPO_ROOT,
            skip_scorer=True,
        )
        body = (bundle / "per_capsule" / "bix-01" / "dag_status.txt").read_text()
        self.assertIn("no_clew_db", body)

    def test_run_provenance_summary_graceful_no_db(self):
        bundle = _bundle.run(
            "B",
            self.runs,
            arms=["scitex", "plain"],
            out_dir=self.out,
            repo=REPO_ROOT,
            skip_scorer=True,
        )
        prov = json.loads(
            (bundle / "per_capsule" / "bix-01" / "provenance_summary.json").read_text()
        )
        # Either no_db (we have claims but no DB) or no_module (clew not installed)
        self.assertIn(prov["status"], {"no_db", "no_module"})
        self.assertEqual(len(prov["claims"]), 2)
        for row in prov["claims"]:
            self.assertIn(row["status"], {"no_db", "no_module"})
            self.assertIsNone(row["chain_length"])
            self.assertIsNone(row["root_file"])

    def test_manifest_sha256s_match_actual_files(self):
        bundle = _bundle.run(
            "B",
            self.runs,
            arms=["scitex", "plain"],
            out_dir=self.out,
            repo=REPO_ROOT,
            skip_scorer=True,
        )
        manifest = json.loads((bundle / "manifest.json").read_text())
        self.assertGreater(manifest["n_files"], 5)
        for entry in manifest["files"]:
            full = bundle / entry["path"]
            self.assertTrue(full.exists(), f"manifest lists missing {entry['path']}")
            expected = hashlib.sha256(full.read_bytes()).hexdigest()
            self.assertEqual(
                entry["sha256"],
                expected,
                f"sha256 mismatch for {entry['path']}",
            )

    def test_idempotent_two_invocations_two_dirs(self):
        out1 = self.root / "bundles" / "first"
        out2 = self.root / "bundles" / "second"
        b1 = _bundle.run(
            "B",
            self.runs,
            arms=["scitex", "plain"],
            out_dir=out1,
            repo=REPO_ROOT,
            skip_scorer=True,
        )
        b2 = _bundle.run(
            "B",
            self.runs,
            arms=["scitex", "plain"],
            out_dir=out2,
            repo=REPO_ROOT,
            skip_scorer=True,
        )
        self.assertNotEqual(b1, b2)
        self.assertTrue(b1.exists() and b2.exists())
        # Both contain the same capsule artefacts
        self.assertTrue((b1 / "per_capsule" / "bix-01" / "claims.json").exists())
        self.assertTrue((b2 / "per_capsule" / "bix-01" / "claims.json").exists())

    def test_default_out_uses_timestamped_dir(self):
        repo = self.root / "fake_repo"
        # Need prompt assets so _copy_template_assets doesn't write stubs;
        # but their absence is also fine. Just check the path shape.
        out = _bundle._default_out_for("A", repo, "20990101T000000Z")
        self.assertEqual(out.parent.parent.name, "cohort_a")
        self.assertEqual(out.parent.name, "_bundles")
        self.assertEqual(out.name, "20990101T000000Z")

    def test_bash_driver_prints_bundle_dir_token(self):
        # End-to-end through the bash wrapper: it should print
        # ``BUNDLE_DIR=<path>`` on the last stdout line.
        out = self.root / "bash_out"
        env = child_env(extra={"PAPER_SCITEX_CLEW_ROOT": str(REPO_ROOT)})
        res = subprocess.run(
            [
                "bash",
                str(BUNDLE_SH),
                "--cohort",
                "B",
                "--runs-root",
                str(self.runs),
                "--out",
                str(out),
                "--no-score",
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            env=env,
        )
        self.assertEqual(
            res.returncode,
            0,
            f"bash driver failed:\nSTDOUT:{res.stdout}\nSTDERR:{res.stderr}",
        )
        last = [l for l in res.stdout.strip().splitlines() if l][-1]
        self.assertTrue(last.startswith("BUNDLE_DIR="), f"got: {last!r}")
        self.assertEqual(last, f"BUNDLE_DIR={out}")
        # And the bundle was actually built.
        self.assertTrue((out / "manifest.json").exists())

    def test_bash_driver_positional_args(self):
        # Positional form: bundle_run.sh <cohort> <runs_root>
        out = self.root / "bash_pos_out"
        env = child_env(extra={"PAPER_SCITEX_CLEW_ROOT": str(REPO_ROOT)})
        res = subprocess.run(
            [
                "bash",
                str(BUNDLE_SH),
                "B",
                str(self.runs),
                "--out",
                str(out),
                "--no-score",
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            env=env,
        )
        self.assertEqual(
            res.returncode,
            0,
            f"bash driver failed:\nSTDOUT:{res.stdout}\nSTDERR:{res.stderr}",
        )
        self.assertTrue((out / "manifest.json").exists())


# ---------------------------------------------------------------------------
# Capsule discovery / parse_capsule_arg / resolve_runs_root
# ---------------------------------------------------------------------------


class TestDiscoveryAndResolve(unittest.TestCase):
    def test_discover_unions_across_arms(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scitex" / "cap-1").mkdir(parents=True)
            (root / "scitex" / "_internal").mkdir(parents=True)  # skipped
            (root / "scitex" / ".hidden").mkdir(parents=True)  # skipped
            (root / "plain" / "cap-2").mkdir(parents=True)
            (root / "plain" / "cap-1").mkdir(parents=True)
            caps = _bundle._discover_capsules(root, ["scitex", "plain"])
            self.assertEqual(caps, ["cap-1", "cap-2"])

    def test_parse_capsule_arg_csv(self):
        out = _bundle._parse_capsule_arg("a,b,c")
        self.assertEqual(out, ["a", "b", "c"])

    def test_parse_capsule_arg_newlines(self):
        out = _bundle._parse_capsule_arg("a\nb\n\nc\n")
        self.assertEqual(out, ["a", "b", "c"])

    def test_parse_capsule_arg_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "caps.txt"
            p.write_text("# comment\nbix-01\nbix-02\n\n")
            out = _bundle._parse_capsule_arg(str(p))
            self.assertEqual(out, ["bix-01", "bix-02"])

    def test_parse_capsule_arg_none(self):
        self.assertIsNone(_bundle._parse_capsule_arg(None))
        self.assertIsNone(_bundle._parse_capsule_arg(""))

    def test_resolve_runs_root_env_override(self):
        save = os.environ.get("CLEW_RUNS_ROOT_B")
        try:
            os.environ["CLEW_RUNS_ROOT_B"] = "/tmp/envroot"
            self.assertEqual(
                _bundle._resolve_runs_root("B", None), Path("/tmp/envroot")
            )
            # Explicit override beats env.
            self.assertEqual(
                _bundle._resolve_runs_root("B", "/tmp/explicit"), Path("/tmp/explicit")
            )
        finally:
            if save is None:
                os.environ.pop("CLEW_RUNS_ROOT_B", None)
            else:
                os.environ["CLEW_RUNS_ROOT_B"] = save


if __name__ == "__main__":
    unittest.main()
