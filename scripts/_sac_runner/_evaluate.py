"""Evaluation of a finished solver run (step 7 of _driver): static +
store manipulation check on a COPY of the workdir and a CLONE of the run DB."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from scripts._runner import _store
from scripts._runner._check import capture_states, static_check
from scripts._runner._files import read_json, write_json
from scripts._runner._layout import CONTAINER_DIR, PG_SOCKET_DIR
from scripts._runner._run import new_run_id

from ._proc import _run

# -- 7. evaluation ------------------------------------------------------------
def store_check(
    image: Path, workdir_copy: Path, agent_path: str, run_db: str, out_dir: Path
) -> dict:
    """claims / runs / ``clew verify --strict`` on a CLONE of the run DB.

    Clew records absolute paths, so the COPY of the workdir is bound at the
    path the agent worked in.
    """
    clone = f"chk_{new_run_id()}"
    bin_dir = out_dir / ".check-bin"
    bin_dir.mkdir()
    shutil.copyfile(CONTAINER_DIR / "check_inner.py", bin_dir / "check_inner.py")
    _store.create_db(clone, template=run_db)
    try:
        proc = _run(
            [
                "apptainer",
                "exec",
                "--containall",
                "--cleanenv",
                "--net",
                "--network",
                "none",
                "--bind",
                f"{workdir_copy}:{agent_path}",
                "--bind",
                f"{bin_dir}:/chk:ro",
                "--bind",
                f"{PG_SOCKET_DIR}:/run/stxpg",
                "--env",
                f"SCITEX_STORE_DSN={_store.container_dsn(clone)}",
                "--pwd",
                agent_path,
                str(image),
                "bash",
                "-lc",
                f"cd {agent_path} && python /chk/check_inner.py",
            ],
            log=out_dir / "check.log",
            timeout=900,
            check=False,
        )
        try:
            return json.loads(proc.stdout)  # stx-allow: STX-IO006 (CLI stdout)
        except ValueError:
            return {"error": f"rc={proc.returncode}"}
    finally:
        _store.drop_db(clone)
        shutil.rmtree(bin_dir, ignore_errors=True)


def evaluate(out_dir: Path, image: Path) -> dict:
    result = read_json(out_dir / "result.json")
    added = read_json(out_dir / "workdir_manifest.json")["diff"]["added"]
    report = {"run_id": result["run_id"], "arm": result["arm"]}
    report["static"] = static_check(out_dir / "workdir", added)
    report["store"] = store_check(
        image,
        out_dir / "workdir",
        result["agent_workdir"],
        result["store"]["db"],
        out_dir,
    )
    store = report["store"]
    verify = store.get("verify_strict") or {}
    report["summary"] = {
        **report["static"]["summary"],
        "claims_registered": len(store.get("claims") or []),
        "clew_runs_recorded": len(store.get("runs") or []),
        "clew_capture_states": capture_states(store.get("runs") or []),
        "verify_strict_exit": verify.get("exit_code"),
        "verify_strict_pass": verify.get("exit_code") == 0,
    }
    write_json(out_dir / "manipulation_check.json", report)
    return report
