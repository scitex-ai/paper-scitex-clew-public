"""One solver run through SAC: stage -> sac agents start -> wait -> stop -> collect -> evaluate.

    run(arm, project_dir, task_file, out_dir, budget_s=2700)

Every agent process runs inside SAC's apptainer launch (group ``solver`` =>
SAC's non-bypassable jail); nothing auto-approving runs on the host. The
driver only prepares inputs, watches for completion, and evaluates.

1. stage    fresh git repo of the project (+ the arm's AGENTS.md) under a
            neutral per-run root; per-run Postgres role + DB behind the
            PgPin relay (scripts/_runner/_egress.py); arm to_home (skills
            copied from the IMAGE's agent venv, gate hook files, hooks).
2. assert   the image's login-shell python + versions against the lock
            (scripts/_runner/_env.assert_env) BEFORE any token is spent;
            host-venv skill projection disabled and proven empty.
3. start    spec committed to the private managed-home spec repo, then
            ``sac agents start <name>``.
4. wait     until <worktree>/DONE (the finish protocol every arm gets) and
            the agent's closing turn ended in Hermes' transcript (bounded),
            or the budget expired (``_completion``).
5. stop     ONE ``sac agents stop``, then SAC's outcome record awaited until
            ``finalized`` (SAC >= 0.40.1); collect Hermes sessions / logs / state.db /
            gate log (never .env, auth or pool files); copy the worktree.
6. clean    ``sac agents delete`` (spec + runtime home), apptainer workdir,
            per-run root.
7. evaluate manipulation check (static + store: claims, runs, ``clew verify
            --strict``) against a COPY of the workdir bound at the agent's
            own path and a CLONE of the run DB.

E1 (strace of the agent tree) is NOT available under SAC (0.39.3-0.40.1): the
harness argv is built by SAC and a spec cannot wrap it (raw_args are
apptainer flags). Recorded as ``e1: unavailable`` in result.json.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import threading
import time
from pathlib import Path

from scripts._runner import _store
from scripts._runner._arms import resolve_arm
from scripts._runner._egress import EgressProxy, PgPin
from scripts._runner._env import assert_env
from scripts._runner._files import (
    dump_yaml,
    manifest,
    manifest_diff,
    read_json,
    sha256_file,
    write_json,
)
from scripts._runner._keys import key_value
from scripts._runner._layout import (
    C_PG_SOCKET_DIR,
    CONTAINER_DIR,
    IMAGE_MANIFEST,
    PG_PORT,
    PG_SOCKET_DIR,
)
from scripts._runner._run import RunError, check_free_space, new_run_id

from . import _layout as L
from ._collect import (  # noqa: F401  (re-exported: the driver's public API)
    COLLECT,
    collect_hermes,
    complete_outcome,
    derive_outcome,
    hermes_homes,
    hermes_usage,
    sac_run_dir,
    stop_agent,
)
from ._completion import DONE_FILE, wait_for_done
from ._evaluate import evaluate, store_check  # noqa: F401
from ._proc import GIT_ID, _git, _last_json, _run, sac  # noqa: F401
from ._spec import (
    fill_patch,
    patch_spec,
    prompt_text,
    render_spec,
    stage_to_home,
    write_spec,
)

#: The managed-home spec repo is shared by concurrent runs of one driver
#: process (E4 launches up to two units at once); its git index is not.
_AGENTS_LOCK = threading.RLock()


# -- small helpers ------------------------------------------------------------
def container_dsn(db: str, role: str) -> str:
    """The run's store as seen in the container, port in the AUTHORITY part.

    Same database as scripts/_runner/_store.container_dsn, but SAC's launch
    guard (runtimes/_apptainer_env_dedup.py) reads only the URL authority and
    refuses ``postgresql:///db?...&port=N`` as "names no port -> 5432".
    """
    return f"postgresql://:{PG_PORT}/{db}?host={C_PG_SOCKET_DIR}&user={role}"


def load_image_manifest(path: Path = IMAGE_MANIFEST) -> dict:
    doc = read_json(path)
    img = Path(doc["image_path"])
    if not img.is_file():
        raise FileNotFoundError(f"solver image from {path} is missing: {img}")
    return doc


#: the venv, and the directory holding its managed Python (its base prefix
#: AND the minor-version alias the venv's bin/python symlink goes through).
_PREFIX_PY = (
    "import json, sys, os; print(json.dumps({'SAC_PREFIX': sys.prefix, "
    "'SAC_PYTHON_ROOT': os.path.dirname(sys.base_prefix)}))"
)


def sac_prefixes() -> dict[str, str]:
    """The SAC venv + its base Python, which SAC requires bound in the container."""
    out = _last_json(_run([str(L.SAC_PY), "-I", "-c", _PREFIX_PY], timeout=60).stdout)
    bad = [p for p in out.values() if p == "/home" or p.startswith("/home/")]
    if bad:
        raise RunError(
            f"SAC installation under /home (the solver jail refuses it): {bad}"
        )
    return out


def check_sac_version(expected: str = L.SAC_VERSION) -> str:
    out = _run([str(L.SAC_BIN), "--version"], env=L.sac_env(), timeout=60).stdout
    if f"version {expected} " not in out:
        raise RunError(
            f"SAC at {L.SAC_BIN} is not {expected}: {out.strip()[:200]}"
        )
    return out.split("(")[0].strip()


# -- 2. pre-flight assertions -------------------------------------------------
_KNOB_PY = """
import json, os, sys
from types import SimpleNamespace
from scitex_dev._core.discovery import discover_packages
from scitex_agent_container.runtimes._hermes_skills import installed_skill_records
path = os.environ["SCITEX_DEV_KNOB_STATE"]
state = {"skills": {p: False for p in sorted(discover_packages())}, "mcp": {}, "cli": {}, "test_execution": {}}
with open(path, "w") as fh:
    json.dump(state, fh, indent=1)
records = installed_skill_records(SimpleNamespace(exclude_skills=[]))
print(json.dumps({"disabled": sorted(state["skills"]), "projected": [r.name for r in records]}))
"""


def disable_host_skills(log: Path) -> dict:
    """SAC projects every skill installed NEXT TO SAC into each Hermes home.

    A solver must see only its arm's skills, so all of them are switched off
    through scitex-dev's own knob (spec ``exclude_skills`` is rejected by the
    v0.39.3 validator) and the projection is proven EMPTY.
    """
    L.KNOB_STATE.parent.mkdir(parents=True, exist_ok=True)
    out = _run(
        [str(L.SAC_PY), "-I", "-c", _KNOB_PY], env=L.sac_env(), log=log, timeout=120
    )
    res = _last_json(out.stdout)
    if res["projected"]:
        raise RunError(f"host skills would still be projected: {res['projected']}")
    return res


def probe_image(image: Path, out: Path, log: Path, store_dsn: str) -> dict:
    """The login-shell python + versions of the image (same probe as scripts/_runner),
    with the same SCITEX_STORE_DSN the spec gives the agent."""
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(CONTAINER_DIR / "probe_env.py", out / "probe_env.py")
    proc = _run(
        [
            "apptainer",
            "exec",
            "--containall",
            "--cleanenv",
            "--env",
            f"SCITEX_STORE_DSN={store_dsn}",
            "--bind",
            f"{out}:/probe",
            str(image),
            "bash",
            "-lc",
            "cd /tmp && python /probe/probe_env.py",
        ],
        log=log,
        timeout=600,
    )
    (out / "probe_env.py").unlink()
    return json.loads(proc.stdout)  # stx-allow: STX-IO006 (CLI stdout)


# -- 1. staging ---------------------------------------------------------------
def stage_project(
    project_dir: Path, agents_md: Path | None, repo: Path, log: Path
) -> tuple[Path, dict]:
    """A clean repo (branch develop) holding the project + AGENTS.md, and the
    agent's LINKED worktree ``<repo>/.worktrees/task`` (branch ``feature/task``:
    SAC's policy only admits topic-prefixed branches).

    SAC's worktree policy accepts an authored linked worktree as is
    (``reuse-explicit``). Handing it the plain repo instead makes it plan a
    worktree in its no-provision pre-pass, rewrite the config's workdir to
    that not-yet-existing path, and then fail to inspect it in the
    provisioning pass (v0.39.3).

    Every project file is committed, INCLUDING files the project's own
    ``.gitignore`` names (``add -f``): the worktree is a checkout of the
    commit, so an ignored input (e.g. a capsule's ``/data/``) would otherwise
    be missing from the agent's cwd (live pilot 2, F12: the agent found the
    data in the parent repo and linked it). The worktree is then proven
    byte-identical to the project (+ the arm's AGENTS.md).
    """
    shutil.copytree(project_dir, repo, symlinks=True)
    if agents_md is not None:
        shutil.copyfile(agents_md, repo / "AGENTS.md")
    _run(["git", "init", "-q", "--template=", "-b", "develop", str(repo)], log=log)
    (repo / ".git" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "info" / "exclude").write_text(".worktrees/\n")
    _git(repo, "add", "-A", "-f", "--", ".", ":(exclude).worktrees", log=log)
    _git(repo, "commit", "-qm", "project", log=log)
    worktree = repo / ".worktrees" / "task"
    _git(repo, "worktree", "add", "-q", "-b", "feature/task", str(worktree), log=log)
    staged = manifest(worktree)
    want = manifest(project_dir)
    if agents_md is not None:
        want["AGENTS.md"] = sha256_file(agents_md)
    got = {k: v for k, v in staged.items() if k != ".git"}
    if got != want:
        diff = manifest_diff(want, got)
        raise RunError(f"staged worktree differs from the project: {diff}")
    return worktree, staged


def ensure_agents_repo(log: Path) -> None:
    """SAC launches only from a proven spec authority; ours is a managed home repo."""
    with _AGENTS_LOCK:
        L.AGENTS_DIR.mkdir(parents=True, exist_ok=True)
        if not (L.AGENTS_DIR / ".git").exists():
            _run(
                ["git", "init", "-q", "--template=", "-b", "main", str(L.AGENTS_DIR)],
                log=log,
            )
            _git(L.AGENTS_DIR, "commit", "-q", "--allow-empty", "-m", "init", log=log)


def commit_agents(msg: str, log: Path) -> None:
    with _AGENTS_LOCK:
        _git(L.AGENTS_DIR, "add", "-A", log=log)
        if _git(L.AGENTS_DIR, "status", "--porcelain").stdout.strip():
            _git(L.AGENTS_DIR, "commit", "-qm", msg, log=log)


_PLAN_PY = """
import json, sys
from scitex_agent_container.config import load_config
from scitex_agent_container._lifecycle._worktree_policy import plan_task_worktree
plan = plan_task_worktree(load_config(sys.argv[1]), provision=False)
print(json.dumps({"worktree": plan.resolved_workdir, "branch": plan.branch}))
"""


def planned_worktree(spec_path: Path, log: Path) -> dict:
    """Where SAC's worktree policy will put the agent's linked worktree."""
    out = _run(
        [str(L.SAC_PY), "-I", "-c", _PLAN_PY, str(spec_path)],
        env=L.sac_env(),
        log=log,
        timeout=120,
    )
    return _last_json(out.stdout)


def key_env(spec: dict) -> dict[str, str]:
    """Value of the run's ONE model key (child env only; never logged).

    spec.sandbox.env.model_key is the only key a sealed run may see; SAC
    refuses a failover pool naming any other.
    """
    name = spec["spec"]["sandbox"]["env"]["model_key"]
    return {name: key_value(name)}


# -- the run ------------------------------------------------------------------
def run(
    arm: str,
    project_dir: str | Path,
    task_file: str | Path | None,
    out_dir: str | Path,
    budget_s: int = 2_700,
    grace_s: int = 300,
    image_manifest: str | Path = IMAGE_MANIFEST,
    check: bool = True,
    keep: bool = False,
    *,
    prompt: str | None = None,
    spec_patch: dict | None = None,
    name_prefix: str = L.NAME_PREFIX,
    sac_version: str = L.SAC_VERSION,
    model_key: str | None = None,
) -> dict:
    """One run through SAC. A solver passes ``task_file`` (task text + the
    solver finish protocol); another role (the E4 reader) passes its full
    ``prompt``, a DECLARED ``spec_patch`` of the shared base spec
    (``_spec.patch_spec``) and its own agent ``name_prefix``. ``model_key``
    pins the run's ONE key (a caller spreading load over chosen slots); it
    must name a slot of :data:`L.MODEL_KEYS`, default: picked by run id."""
    if model_key is not None and model_key not in L.MODEL_KEYS:
        raise ValueError(f"model_key {model_key!r} is not in the pool {L.MODEL_KEYS}")
    if (task_file is None) == (prompt is None):
        raise ValueError("give exactly one of task_file and prompt")
    project_dir, out_dir = Path(project_dir), Path(out_dir)
    prompt = prompt if prompt is not None else prompt_text(Path(task_file))
    if out_dir.exists() and any(out_dir.iterdir()):
        raise RunError(f"out_dir not empty: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    log = out_dir / "driver.log"
    arm_obj = resolve_arm(arm)
    img_doc = load_image_manifest(Path(image_manifest))
    image = Path(img_doc["image_path"])
    free_gb = check_free_space([L.ROOT, out_dir])

    rid = new_run_id()
    name = name_prefix + rid
    root = L.RUNS / rid
    repo = root / "project"
    db = role = f"run_{rid}"
    spec_dir = L.AGENTS_DIR / name
    result: dict = {
        "run_id": rid,
        "agent_name": name,
        "arm": arm_obj.name,
        "arm_description": arm_obj.description,
        "agents_md": str(arm_obj.agents_md) if arm_obj.agents_md else None,
        "skills": list(arm_obj.skills),
        "image": str(image),
        "image_manifest": img_doc,
        "budget_s": budget_s,
        "task_sha256": sha256_file(Path(task_file)) if task_file else None,
        "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
        "spec_patch": spec_patch or {},
        "project_dir": str(project_dir.resolve()),
        "free_gb_preflight": free_gb,
        "launcher": "sac",
        "egress": {"mode": "allowlist (SAC spec.sandbox); see sac_outcome.egress"},
        "e1": "unavailable under SAC (no supported way to wrap the harness in strace)",
        "store": {"db": db, "role": role, "host_dsn": _store.host_dsn(db)},
    }
    proxy = None
    started = False
    t0 = time.time()
    try:
        result["sac_version"] = check_sac_version(sac_version)
        root.mkdir(parents=True)
        worktree, before = stage_project(project_dir, arm_obj.agents_md, repo, log)
        result["agent_workdir"] = str(worktree)
        # the agent sees its worktree at the same path (bound at its own path)
        result["container_project"] = str(worktree)

        # 2. pre-flight: image env + host-skill projection (no tokens yet)
        pre = probe_image(image, out_dir / ".probe", log, container_dsn(db, role))
        shutil.rmtree(out_dir / ".probe", ignore_errors=True)
        write_json(out_dir / "env_probe_pre.json", pre)
        env_assert = assert_env(pre)
        write_json(out_dir / "env_assert.json", env_assert)
        if not env_assert["pass"]:
            raise RunError("environment assertion failed; see env_assert.json")
        result["host_skills"] = disable_host_skills(log)

        # 1b. store: per-run role + DB, reachable only through the pin relay
        _store.create_role(role)
        _store.create_db(db, owner=role)
        pg_dir = root / "pg"
        for sub in ("egress",):
            (root / sub).mkdir()
        # EgressProxy is used ONLY for its PgPin relay: its CONNECT socket is
        # never bound into the container and its (empty) egress logs stay in
        # the run root, so no result can be mistaken for an egress-controlled run.
        proxy = EgressProxy(
            root / "egress" / "unused.sock",
            root / "egress",
            allow=(),
            pg_pin=PgPin(
                sock=pg_dir / _store.socket_name(),
                upstream=Path(PG_SOCKET_DIR) / _store.socket_name(),
                user=role,
                databases=frozenset({db}),
            ),
        ).start()

        # 3. spec + to_home, committed to the managed-home spec repo. SAC's
        # start refuses a DIRTY spec repo, so a concurrent run's write
        # (to_home, spec, its removal) must never fall between another
        # run's commit and its start: the whole span holds the lock
        # (live pilot 2, F13: SpecAuthorityError on 1 of 16 E4 units).
        with _AGENTS_LOCK:
            ensure_agents_repo(log)
            result["to_home"] = stage_to_home(arm_obj, image, spec_dir / "to_home")
            values = {
                "REPO": str(repo),
                "WORKDIR": str(worktree),
                "PG_DIR": str(pg_dir),
                "MODEL_KEY": model_key or L.model_key_for(rid),
                "SANDBOX_ROOT": str(L.SANDBOX_ROOT),
                **sac_prefixes(),
                "STORE_DSN": container_dsn(db, role),
                "IMAGE": str(image),
                "PROMPT": prompt,
                "BUDGET_S": str(budget_s),
            }
            spec = write_spec(spec_dir / "spec.yaml", render_spec(values))
            if spec_patch:
                # a patch value may name a per-run path ({{ WORKDIR }}, ...)
                spec = patch_spec(spec, fill_patch(spec_patch, values))
                (spec_dir / "spec.yaml").write_text(dump_yaml(spec))
            plan = planned_worktree(spec_dir / "spec.yaml", log)
            if Path(plan["worktree"]) != worktree:
                raise RunError(f"SAC would not use the staged worktree: {plan}")
            shutil.copyfile(spec_dir / "spec.yaml", out_dir / "spec.yaml")
            commit_agents(f"run {rid}", log)

            child_env = {**L.sac_env(), **key_env(spec)}
            t_start = time.time()
            sac("agents", "start", name, "-y", log=out_dir / "sac.log", env=child_env)
        started = True
        result["completion"] = wait_for_done(
            worktree,
            hermes_homes(name, root),
            deadline=t_start + budget_s + grace_s,
            scratch=root,
        )
        result["agent_wall_s"] = round(time.time() - t_start, 1)
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        if started:
            result["sac_stop"] = stop_agent(name, out_dir / "sac.log")
        result["hermes_collected"] = collect_hermes(
            hermes_homes(name, root), out_dir / "hermes"
        )
        result["hermes_usage"] = hermes_usage(out_dir / "hermes" / "state.db")
        sac_out = sac_run_dir(name) / "out"
        if sac_out.is_dir():
            shutil.copytree(sac_out, out_dir / "sac_out", dirs_exist_ok=True)
            result["sac_outcome"] = read_json(sac_out / "outcome.json")
            complete_outcome(out_dir, result, log)
        wt = Path(result.get("agent_workdir") or "/nonexistent")
        if wt.is_dir():
            shutil.copytree(wt, out_dir / "workdir", symlinks=True)
            after = manifest(wt)
            write_json(
                out_dir / "workdir_manifest.json",
                {
                    "before": before,
                    "after": after,
                    "diff": manifest_diff(before, after),
                },
            )
            done = wt / DONE_FILE
            result["answer"] = done.read_text().strip() if done.is_file() else None
        if proxy is not None:
            # only the store pin is in use (no egress proxy under SAC)
            result["store_pin"] = proxy.stop().get("postgres_pin")
        if not keep:
            with _AGENTS_LOCK:
                if spec_dir.exists() or started:
                    sac("agents", "delete", name, "-y", log=out_dir / "sac.log", check=False)  # fmt: skip
                shutil.rmtree(spec_dir, ignore_errors=True)
                if (L.AGENTS_DIR / ".git").is_dir():
                    commit_agents(f"remove {rid}", log)
            if sac_run_dir(name).is_symlink():
                shutil.rmtree(sac_run_dir(name).resolve(), ignore_errors=True)
            shutil.rmtree(L.RUNTIME_DIR / name, ignore_errors=True)
            shutil.rmtree(root, ignore_errors=True)
            # SAC's per-agent scratch (apptainer --workdir, /uvwork)
            shutil.rmtree(L.SAC_SCRATCH / name, ignore_errors=True)
        result["wall_s"] = round(time.time() - t0, 1)
        write_json(out_dir / "result.json", result)
    if check:
        result["manipulation_check"] = evaluate(out_dir, image)["summary"]
        write_json(out_dir / "result.json", result)
    return result
