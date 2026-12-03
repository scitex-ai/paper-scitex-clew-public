"""One-shot, containerised agent run.

    run(arm, project_dir, task_file, out_dir, key_var, image, ...)

Lifecycle (every agent process runs INSIDE apptainer; nothing with
auto-approval ever runs on the host):

1. stage   — random run id; copy the project, task text, entry scripts and
             (arm) AGENTS.md into a neutrally named staging dir; render the
             Hermes profile; create the run's private Postgres database.
2. prepare — container: probe the login-shell python + versions, stage the
             arm's skills FROM THE INSTALLED PACKAGES of the agent venv.
             The host asserts the probe against the lock; a mismatch fails
             the run BEFORE any token is spent.
3. agent   — container: hermes one-shot (optionally under strace, tracer =
             parent of the whole agent tree), stream-json transcript.
4. post    — container: probe again (records pip drift).
5. collect — out_dir/{transcript.jsonl, stderr.txt, result.json,
             env_assert.json, strace.log?, workdir/, workdir_manifest.json}.

Isolation: --containall --cleanenv, explicit binds only (project copy rw,
task/bin ro, /out rw, the private Postgres socket dir). A per-run directory
overlay (--overlay <stage>/overlay, fuse-overlayfs, unprivileged) makes the
image writable so an agent may pip install into the image's venv without it
reaching the host or the SIF; it is deleted with the stage. It replaces
--writable-tmpfs, whose RAM overlay is capped by apptainer.conf's
``sessiondir max size`` (64 MB here): on 2026-11-17 an 89 kB pip install
failed with ENOSPC against that cap. --workdir <stage>/work likewise backs
the container's /tmp and /var/tmp with the stage instead of that tmpfs.
The stage lives under SCITEX_RUNNER_STAGE (point it at a large volume).

Pre-flight: every filesystem the run writes to (the stage, out_dir, ``/``
for /var/lib/apptainer and the private Postgres, APPTAINER_TMPDIR) must have
at least SCITEX_RUNNER_MIN_FREE_GB (default 20) free, checked BEFORE any
container starts or any token is spent.

Only the ONE chosen key variable enters the container (via an env file that
is never bound into it and is deleted after the run).

Egress (``egress="allowlist"``, default; see _egress.py): every container
runs with ``--net --network none``; the agent tree additionally runs behind
netgw, whose only way out is the host's allowlisting CONNECT proxy (model
endpoint + PyPI). Blocked attempts -> out_dir/egress_blocked.jsonl, tunnels
-> egress_allowed.jsonl, summary -> result.json ``egress``.
``egress="open"`` (debugging only) keeps the host network and is recorded.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import time
from pathlib import Path

from . import _egress, _hermes, _store
from ._arms import Arm, resolve_arm
from ._env import assert_env, drift
from ._files import manifest, manifest_diff, read_json, sha256_file, write_json
from ._keys import key_value
from ._layout import (
    C_BIN,
    C_HERMES_HOME,
    C_HOME,
    C_OUT,
    C_PG_SOCKET_DIR,
    C_PROJECT,
    C_QUERY,
    C_TASK_DIR,
    CONTAINER_DIR,
    LOCK_FILE,
    PG_SOCKET_DIR,
    STAGE_ROOT,
)
from scripts._shared._subenv import APPTAINER_NAMES, child_env

#: Mirrors scripts/_capture_recall/_strace.py::TRACED_SYSCALLS ("?" = skip if
#: the arch lacks it) so that parser reads the in-container log unchanged.
TRACED_SYSCALLS = (
    "?open,openat,?openat2,?creat,?rename,renameat,?renameat2,?unlink,unlinkat,"
    "execve,?execveat,chdir,fchdir,clone,?clone3,?fork,?vfork"
)
STRACE_FLAGS = f"-f -qq -y -s 4096 -e trace={TRACED_SYSCALLS}"
CONTAINER_FILES = ("entry.sh", "probe_env.py", "check_inner.py", "netgw.py")


class RunError(RuntimeError):
    pass


#: Minimum free space (GB) on every filesystem a run writes to.
MIN_FREE_GB = float(os.environ.get("SCITEX_RUNNER_MIN_FREE_GB", "20"))


def _nearest_existing(path: Path) -> Path:
    path = Path(path).absolute()
    while not path.exists():
        path = path.parent
    return path


def check_free_space(paths: list[str | Path], min_gb: float = MIN_FREE_GB) -> dict:
    """Free GB per path; raise RunError if any is below ``min_gb``.

    A path that does not exist yet is measured at its nearest existing parent.
    """
    free = {
        str(p): round(shutil.disk_usage(_nearest_existing(Path(p))).free / 1e9, 1)
        for p in paths
    }
    low = {p: gb for p, gb in free.items() if gb < min_gb}
    if low:
        raise RunError(f"pre-flight: less than {min_gb:g} GB free on {low}")
    return free


def write_paths(out_dir: str | Path) -> list[Path]:
    """Every location a run writes to (see the module docstring)."""
    paths = [STAGE_ROOT, Path(out_dir), Path("/")]
    if os.environ.get("APPTAINER_TMPDIR"):
        paths.append(Path(os.environ["APPTAINER_TMPDIR"]))
    return paths


def read_exit_code(path: Path) -> int | None:
    """The integer in ``path``; None if it is absent, empty or partial.

    An empty or truncated file (e.g. the container hit ENOSPC while writing
    it) must not abort collection of the evidence that did get written.
    """
    text = path.read_text().strip() if path.is_file() else ""
    try:
        return int(text)
    except ValueError:
        return None


def new_run_id() -> str:
    """Random, content-free id (never derived from a capsule id or task)."""
    return "r" + secrets.token_hex(6)


def apptainer_argv(
    image: str | Path,
    stage: Path,
    dsn: str,
    subcommand: list[str],
    env: dict[str, str] | None = None,
    env_file: Path | None = None,
    egress: str = "allowlist",
    egress_dir: Path | None = None,
    pg_socket_dir: str | Path = PG_SOCKET_DIR,
) -> list[str]:
    """``egress="allowlist"``: loopback-only network; with ``egress_dir`` the
    host proxy's socket dir is bound at /run/egress for netgw."""
    if egress not in _egress.MODES:
        raise ValueError(f"egress must be one of {_egress.MODES}: {egress!r}")
    argv = [
        "apptainer",
        "exec",
        "--containall",
        "--cleanenv",
        "--overlay",
        str(stage / "overlay"),
        "--workdir",
        str(stage / "work"),
        "--home",
        f"{stage / 'home'}:{C_HOME}",
        "--bind",
        f"{stage / 'project'}:{C_PROJECT}",
        "--bind",
        f"{stage / 'task'}:{C_TASK_DIR}:ro",
        "--bind",
        f"{stage / 'bin'}:{C_BIN}:ro",
        "--bind",
        f"{stage / 'out'}:{C_OUT}",
        "--bind",
        f"{pg_socket_dir}:{C_PG_SOCKET_DIR}",
        "--pwd",
        C_PROJECT,
        "--env",
        f"HERMES_HOME={C_HERMES_HOME}",
        "--env",
        f"SCITEX_STORE_DSN={dsn}",
    ]
    if egress == "allowlist":
        argv[4:4] = ["--net", "--network", "none"]
        if egress_dir is not None:
            argv += [
                "--bind",
                f"{egress_dir}:{_egress.C_EGRESS_DIR}",
                "--bind",
                f"{_egress.TUN_DEVICE}:{_egress.TUN_DEVICE}",
                "--env",
                f"RUNNER_EGRESS_SOCK={_egress.C_EGRESS_DIR}/{_egress.SOCK_NAME}",
            ]
    for k, v in (env or {}).items():
        argv += ["--env", f"{k}={v}"]
    if env_file is not None:
        argv += ["--env-file", str(env_file)]
    return [*argv, str(image), "bash", f"{C_BIN}/entry.sh", *subcommand]


def _exec(argv: list[str], timeout: float, log: Path) -> int:
    with open(log, "ab") as fh:
        fh.write(("\n$ " + " ".join(argv[-3:]) + "\n").encode())
        fh.flush()
        try:
            proc = subprocess.run(
                argv,
                stdout=fh,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                env=child_env(*APPTAINER_NAMES),
            )
        except subprocess.TimeoutExpired:
            fh.write(b"\n[runner] TIMEOUT\n")
            return 124
    return proc.returncode


def parse_transcript(path: Path) -> dict:
    """The final ``{"type": "result", ...}`` event of a stream-json transcript."""
    result = None
    n_events = 0
    if path.is_file():
        for line in path.read_text(errors="replace").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)  # stx-allow: STX-IO006
            except ValueError:
                continue
            n_events += 1
            if ev.get("type") == "result":
                result = ev
    return {"result_event": result, "n_events": n_events}


def summarize_gate_log(path: Path) -> dict | None:
    """What the SciTeX gate showed the agent (stx_gate.jsonl), or None if absent."""
    if not path.is_file():
        return None
    events = []
    for line in path.read_text(errors="replace").splitlines():
        try:
            events.append(json.loads(line))  # stx-allow: STX-IO006
        except ValueError:
            continue
    rules: set[str] = set()
    for ev in events:
        for counts in (ev.get("files") or {}).values():
            rules.update(counts.get("rules") or ())
    return {
        "feedback_events": sum(e.get("event") == "feedback" for e in events),
        "finish_gate": [
            {k: e.get(k) for k in ("attempt", "decision", "clew_exit", "abstained")}
            for e in events
            if e.get("event") == "pre_verify"
        ],
        "rules_shown": sorted(rules),
    }


def _stage(
    run_id: str,
    arm: Arm,
    project_dir: Path,
    task_file: Path,
    image: Path,
    key_var: str,
    max_turns: int,
) -> tuple[Path, dict]:
    stage = STAGE_ROOT / run_id
    for d in (
        "home", "task", "bin", "out", "secret", "work", "overlay", "egress", "pg"
    ):
        (stage / d).mkdir(parents=True, exist_ok=False)
    shutil.copytree(project_dir, stage / "project", symlinks=True)
    if arm.agents_md is not None:
        shutil.copyfile(arm.agents_md, stage / "project" / "AGENTS.md")
    subprocess.run(
        ["git", "init", "-q", str(stage / "project")],
        check=True,
        timeout=30,
        env=child_env(),
    )
    shutil.copyfile(task_file, stage / "task" / "query.txt")
    for name in CONTAINER_FILES:
        shutil.copyfile(CONTAINER_DIR / name, stage / "bin" / name)

    hermes_home = stage / "home" / ".hermes"
    hermes_home.mkdir()
    seeded = _hermes.seed_profile(hermes_home, image)
    (hermes_home / "config.yaml").write_text(
        _hermes.render_config(
            key_var,
            session_header=run_id,
            max_turns=max_turns,
            extra=arm.hermes.get("config"),
        )
    )
    hermes_files = _hermes.stage_files(hermes_home, arm.hermes.get("files") or {})

    env_file = stage / "secret" / "env"
    env_file.touch(mode=0o600)
    env_file.write_text(f"{key_var}={key_value(key_var)}\n")
    os.chmod(stage / "secret", 0o700)
    return stage, {
        "seeded_profile": seeded,
        "env_file": env_file,
        "hermes_files": hermes_files,
    }


def run(
    arm: str,
    project_dir: str | Path,
    task_file: str | Path,
    out_dir: str | Path,
    key_var: str,
    image: str | Path,
    skills: list[str] | None = None,
    agents_md: str | Path | None | object = ...,
    max_turns: int = 60,
    budget_s: int = 900,
    trace: bool = False,
    keep_stage: bool = False,
    dry_run: bool = False,
    egress: str = "allowlist",
) -> dict:
    """Run one arm once; returns (and writes) out_dir/result.json.

    ``dry_run`` stops after the environment assertion (no agent, no tokens).
    """
    if egress not in _egress.MODES:
        raise RunError(f"egress must be one of {_egress.MODES}: {egress!r}")
    project_dir, task_file, image = Path(project_dir), Path(task_file), Path(image)
    out_dir = Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise RunError(f"out_dir not empty: {out_dir}")
    for p in (project_dir, task_file, image):
        if not p.exists():
            raise FileNotFoundError(p)
    arm_obj = resolve_arm(arm, skills=skills, agents_md=agents_md)
    free_gb = check_free_space(write_paths(out_dir))
    out_dir.mkdir(parents=True, exist_ok=True)

    run_id = new_run_id()
    db = f"run_{run_id}"
    # allowlist: a per-run NOSUPERUSER role, reachable only via the pin relay
    role = db if egress == "allowlist" else _store.PG_USER
    dsn = _store.container_dsn(db, user=role)
    stage, info = _stage(
        run_id, arm_obj, project_dir, task_file, image, key_var, max_turns
    )
    log = out_dir / "runner.log"
    before = manifest(stage / "project")
    result: dict = {
        "run_id": run_id,
        "arm": arm_obj.name,
        "arm_description": arm_obj.description,
        "agents_md": str(arm_obj.agents_md) if arm_obj.agents_md else None,
        "skills": list(arm_obj.skills),
        "key_var": key_var,
        "image": str(image.resolve()),
        "lock": str(LOCK_FILE),
        "max_turns": max_turns,
        "budget_s": budget_s,
        "trace": trace,
        "strace_flags": STRACE_FLAGS if trace else None,
        "store": {
            "db": db,
            "role": role,
            "container_dsn": dsn,
            "host_dsn": _store.host_dsn(db),
        },
        "container_project": C_PROJECT,
        "seeded_profile": info["seeded_profile"],
        "hermes_files": info["hermes_files"],
        "hermes_config_extra": arm_obj.hermes.get("config") or {},
        "task_sha256": sha256_file(task_file),
        "stage_root": str(STAGE_ROOT),
        "free_gb_preflight": free_gb,
        "egress": dict(_egress.OPEN_SUMMARY) if egress == "open" else None,
    }
    proxy = None
    pg_dir = stage / "pg" if egress == "allowlist" else PG_SOCKET_DIR
    t0 = time.time()
    try:
        if egress == "allowlist":
            _store.create_role(role)
            _store.create_db(db, owner=role)
            proxy = _egress.EgressProxy(
                stage / "egress" / _egress.SOCK_NAME,
                out_dir,
                pg_pin=_egress.PgPin(
                    sock=pg_dir / _store.socket_name(),
                    upstream=Path(PG_SOCKET_DIR) / _store.socket_name(),
                    user=role,
                    databases=frozenset({db}),
                ),
            ).start()
        else:
            _store.create_db(db)
        # -- prepare: probe + skills (no key in the container yet) ---------
        skill_specs = [f"{n}={arm_obj.skill_paths[n]}" for n in arm_obj.skills]
        for sub in (
            ["probe", "pre"],
            ["stage-skills", *skill_specs] if skill_specs else None,
        ):
            if sub is None:
                continue
            rc = _exec(
                apptainer_argv(
                    image, stage, dsn, sub, egress=egress, pg_socket_dir=pg_dir
                ),
                600,
                log,
            )
            if rc != 0:
                raise RunError(f"prepare step {sub[0]} failed (rc={rc}); see {log}")
        pre = read_json(stage / "out" / "env_probe_pre.json")
        env_assert = assert_env(pre)
        write_json(out_dir / "env_assert.json", env_assert)
        if not env_assert["pass"]:
            raise RunError("environment assertion failed; see env_assert.json")
        result["dry_run"] = dry_run
        if dry_run:
            return result

        # -- agent --------------------------------------------------------
        agent_env = {
            "RUNNER_MAX_TURNS": str(max_turns),
            "RUNNER_BUDGET_S": str(budget_s),
            "RUNNER_SKILLS": ",".join(arm_obj.skills),
            "RUNNER_TRACE": "1" if trace else "0",
            "RUNNER_TRACE_SYSCALLS": TRACED_SYSCALLS,
        }
        t_agent = time.time()
        rc = _exec(
            apptainer_argv(
                image,
                stage,
                dsn,
                ["agent"],
                env=agent_env,
                env_file=info["env_file"],
                egress=egress,
                egress_dir=stage / "egress" if egress == "allowlist" else None,
                pg_socket_dir=pg_dir,
            ),
            budget_s + 300,
            log,
        )
        result["agent_wall_s"] = round(time.time() - t_agent, 1)
        result["container_exit"] = rc
        info["env_file"].unlink()

        # -- post probe ---------------------------------------------------
        _exec(
            apptainer_argv(
                image,
                stage,
                dsn,
                ["probe", "post"],
                egress=egress,
                pg_socket_dir=pg_dir,
            ),
            600,
            log,
        )
        post_path = stage / "out" / "env_probe_post.json"
        if post_path.is_file():
            env_assert["post_drift"] = drift(pre, read_json(post_path))
            write_json(out_dir / "env_assert.json", env_assert)
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        if info["env_file"].exists():
            info["env_file"].unlink()
        if proxy is not None:
            result["egress"] = proxy.stop()
        result["wall_s"] = round(time.time() - t0, 1)
        _collect(stage, out_dir, result, before, image)
        if not keep_stage:
            shutil.rmtree(stage, ignore_errors=True)
    return result


def _collect(
    stage: Path, out_dir: Path, result: dict, before: dict, image: Path
) -> None:
    out = stage / "out"
    for name in (
        "transcript.jsonl",
        "stderr.txt",
        "strace.log",
        "env_probe_pre.json",
        "env_probe_post.json",
        "stx_gate.jsonl",
    ):
        if (out / name).is_file():
            shutil.copyfile(out / name, out_dir / name)
    result["stx_gate"] = summarize_gate_log(out / "stx_gate.jsonl")
    result["agent_exit_code"] = read_exit_code(out / "agent_exit_code")
    parsed = parse_transcript(out / "transcript.jsonl")
    ev = parsed["result_event"] or {}
    result.update(
        {
            "transcript_events": parsed["n_events"],
            "hermes_exit_code": ev.get("exit_code"),
            "tokens": ev.get("tokens"),
            "duration_ms": ev.get("duration_ms"),
            "answer": ev.get("text"),
            "hermes_session_id": ev.get("session_id"),
        }
    )
    if (stage / "project").is_dir():
        shutil.copytree(stage / "project", out_dir / "workdir", symlinks=True)
        after = manifest(stage / "project")
        write_json(
            out_dir / "workdir_manifest.json",
            {"before": before, "after": after, "diff": manifest_diff(before, after)},
        )
    sessions = stage / "home" / ".hermes" / "sessions"
    if sessions.is_dir():
        shutil.copytree(sessions, out_dir / "hermes_sessions", symlinks=True)
    if ev.get("exit_code") == 0:
        result["seed_saved"] = _hermes.save_seed(stage / "home" / ".hermes", image)
    write_json(out_dir / "result.json", result)
