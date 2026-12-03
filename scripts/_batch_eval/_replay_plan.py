"""Pure planning for a REPLAY of a finished run (no containers, no database).

A replay re-executes the ``@session`` scripts an agent ran, from the agent's
final project state, under a chosen image — so two SciTeX stacks can be
compared on the SAME code and data without new LLM runs:

1. :func:`stage_input_tree` builds the replay tree from the run's INPUT
   tree (the prepared project) plus the agent's scripts and configs (and
   its manuscript): no output of the run exists when the replay starts.
2. :func:`replay_steps` orders the original session records (argv, cwd,
   interpreter) by start time. A session started from ``python -c`` whose
   record holds no code is recovered from the agent's own command in the
   transcript (:func:`recover_dash_c`), and marked as such.
3. :func:`restore_requirements` lists the distributions the agent installed
   into its (discarded) overlay, so the replay environment matches the run's.
4. :func:`relocate` moves a plan recorded at another project path (a SAC
   run works in its own worktree path) to :data:`C_PROJECT`, where every
   replay runs.
5. :func:`claim_kwargs` rebuilds an original claim registration with session
   ids mapped to the replay's ids (:func:`map_session_ids`).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
from datetime import UTC, datetime
from pathlib import Path

C_PROJECT = "/work/project"
#: scitex-session ids, e.g. 2026Y-11M-17D-10h02m54s_klu0
SESSION_ID = re.compile(r"\d{4}Y-\d{2}M-\d{2}D-\d{2}h\d{2}m\d{2}s_[A-Za-z0-9]{4}")
#: Distributions the replay never restores: the stack under test.
_STACK_PREFIX = "scitex"


#: Files an agent AUTHORS for a pipeline (as opposed to results it produces).
CODE_SUFFIXES = frozenset({".py", ".ipynb", ".r", ".sh", ".jl", ".m"})
CONFIG_SUFFIXES = frozenset({".yaml", ".yml", ".toml", ".cfg", ".ini"})
#: Never part of a replay tree: VCS metadata, Clew/session state, the finish marker.
_NOT_PROJECT = (".git", ".scitex", "DONE")


def is_agent_script(rel: str) -> bool:
    """An agent-authored code or configuration file, by name alone: a code
    or config suffix (``.json`` only inside a ``config``/``configs`` dir),
    never inside a ``*_out`` session output dir."""
    parts = Path(rel).parts
    if any(p.endswith("_out") for p in parts[:-1]) or parts[0] in _NOT_PROJECT:
        return False
    suffix = Path(rel).suffix.lower()
    if suffix in CODE_SUFFIXES or suffix in CONFIG_SUFFIXES:
        return True
    return suffix == ".json" and any(p in ("config", "configs") for p in parts[:-1])


def _place(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_symlink():
        os.symlink(os.readlink(src), dst)
    else:
        shutil.copy2(src, dst)


def stage_input_tree(final: Path, wm: dict, dest: Path, keep: list[str] = (),
                     original: Path | None = None) -> dict:  # fmt: skip
    """The replay tree of a finished run: its INPUT tree plus its scripts.

    ``wm`` is the run's workdir manifest (``before`` = the prepared project
    as the agent got it, ``diff`` against the final ``after``). ``dest`` gets

    * every input file (``before``) whose bytes are unchanged at the end;
    * an input the agent CHANGED: the agent's version if it is a script or
      config (:func:`is_agent_script`), else the original from ``original``
      (the prepared project) when given; a deleted input from ``original``;
    * every ADDED agent script/config, and the files named in ``keep``
      (the claims' manuscript files: authored text no session writes);

    and nothing else: no session output, run dir, Clew state, result the
    agent made by hand, or link stx.io left. So no previous output exists
    when the replay starts (live pilot 2026-11-19, F4: the replay of a SAC
    run, which has no syscall trace to name its outputs, read stale ones).
    Returns what was kept and dropped, by reason.
    """
    before, diff = wm["before"], wm["diff"]
    rep: dict[str, list[str]] = {k: [] for k in ("input", "input_changed_agent", "input_original",
                                                 "input_lost", "script", "kept", "dropped")}  # fmt: skip
    dest.mkdir(parents=True)
    changed = set(diff.get("modified") or []) | set(diff.get("deleted") or [])
    for rel in sorted(before):
        if Path(rel).parts[0] in _NOT_PROJECT:
            continue
        if rel not in changed:
            _place(final / rel, dest / rel)
            rep["input"].append(rel)
        elif (final / rel).exists() and is_agent_script(rel):
            _place(final / rel, dest / rel)
            rep["input_changed_agent"].append(rel)
        elif original is not None and (original / rel).exists():
            _place(original / rel, dest / rel)
            rep["input_original"].append(rel)
        else:
            rep["input_lost"].append(rel)
    keep = set(keep)
    for rel in diff.get("added") or []:
        if rel in keep and (final / rel).exists():
            _place(final / rel, dest / rel)
            rep["kept"].append(rel)
        elif is_agent_script(rel) and not (final / rel).is_symlink():
            _place(final / rel, dest / rel)
            rep["script"].append(rel)
        else:
            rep["dropped"].append(rel)
    rep["dir_links"] = _dir_links(final, dest)
    rep["dirs"] = _dirs(final, dest)
    return rep


def _dirs(final: Path, dest: Path) -> list[str]:
    """The final tree's DIRECTORIES (empty in the replay tree when they held
    only outputs): code may write into a directory it expects to exist, e.g.
    ``open('../results/x.txt', 'w')`` into a ``results/`` the agent made by
    hand (live pilot 2, A3-p2). A directory holds no result, so keeping the
    layout leaves no stale output; session output and Clew dirs are skipped."""
    made = []
    for dirpath, dirnames, _ in os.walk(final):
        rel_dir = Path(dirpath).relative_to(final)
        keep = []
        for d in dirnames:
            rel = Path(*rel_dir.parts, d)
            if (Path(dirpath) / d).is_symlink() or _is_output_path(rel.parts):
                continue
            keep.append(d)
            if not (dest / rel).exists():
                (dest / rel).mkdir(parents=True)
                made.append(rel.as_posix())
        dirnames[:] = keep
    return sorted(made)


def _is_output_path(parts) -> bool:
    return any(p.endswith("_out") or p in _NOT_PROJECT for p in parts)


def _dir_links(final: Path, dest: Path) -> list[str]:
    """Agent-made links to DIRECTORIES (a manifest lists files only), e.g. a
    ``datasets -> data`` alias the scripts read through; a link into a
    session output dir or Clew state is an output and is not recreated."""
    out = []
    for dirpath, dirnames, _ in os.walk(final):
        rel_dir = Path(dirpath).relative_to(final)
        dirnames[:] = [d for d in dirnames if not _is_output_path((*rel_dir.parts, d))
                       or (Path(dirpath) / d).is_symlink()]  # fmt: skip
        for d in list(dirnames):
            p = Path(dirpath) / d
            if not p.is_symlink():
                continue
            dirnames.remove(d)
            rel = (rel_dir / d).as_posix()
            if _is_output_path(Path(rel).parts) or _is_output_path(
                Path(os.readlink(p)).parts
            ):
                continue
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            os.symlink(os.readlink(p), dest / rel)
            out.append(rel)
    return sorted(out)


def _ms(started_at: str) -> float:
    """A session record's start (container clock = UTC) as epoch ms."""
    t = datetime.fromisoformat(started_at)
    if t.tzinfo is None:
        t = t.replace(tzinfo=UTC)
    return t.timestamp() * 1_000


def _shell_commands(transcript: Path) -> list[tuple[float, str]]:
    """``(timestamp_ms, command)`` of every terminal tool call, in order."""
    out = []
    if not transcript.is_file():
        return out
    for line in transcript.read_text(errors="replace").splitlines():
        try:
            ev = json.loads(line)  # stx-allow: STX-IO006
        except ValueError:
            continue
        cmd = (ev.get("input") or {}).get("command") if isinstance(ev, dict) else None
        if (
            ev.get("type") == "tool_use"
            and isinstance(cmd, str)
            and ev.get("timestamp")
        ):
            out.append((float(ev["timestamp"]), cmd))
    return out


def dash_c_code(command: str) -> str | None:
    """The code of the first ``python* -c CODE`` in a shell command line."""
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        toks = list(lex)
    except ValueError:
        return None
    for i, t in enumerate(toks[:-2]):
        if re.fullmatch(r"(\S*/)?python3?(\.\d+)?", t) and toks[i + 1] == "-c":
            return toks[i + 2]
    return None


def recover_dash_c(commands: list[tuple[float, str]], started_ms: float, window_s: float = 120) -> dict | None:  # fmt: skip
    """The latest agent command before ``started_ms`` that ran ``python -c``
    (within ``window_s``); None when there is none."""
    for ts, cmd in reversed(commands):
        if ts > started_ms:
            continue
        if (started_ms - ts) / 1_000 > window_s:
            return None
        code = dash_c_code(cmd)
        if code is not None:
            return {"code": code, "lag_s": round((started_ms - ts) / 1_000, 1)}
    return None


def replay_steps(runs: list[dict], transcript: Path | None = None) -> list[dict]:
    """Original session records in start order, as executable steps."""
    commands = _shell_commands(transcript) if transcript else []
    steps = []
    for r in sorted(runs, key=lambda r: r.get("started_at") or ""):
        md = r.get("metadata") or {}
        argv = list(md.get("argv") or [])
        step = {
            "orig_session_id": r["session_id"],
            "orig_status": r.get("status"),
            "script_path": r.get("script_path"),
            "argv": argv,
            "cwd": md.get("cwd") or C_PROJECT,
            "python": (md.get("python") or {}).get("executable"),
            "source": "record",
        }
        if argv[:1] == ["-c"] and len(argv) == 1:
            rec = recover_dash_c(commands, _ms(r["started_at"])) if r.get("started_at") else None  # fmt: skip
            if rec is None:
                step.update(source="unrecoverable", argv=None)
            else:
                step.update(source="transcript", argv=["-c", rec["code"]], lag_s=rec["lag_s"])  # fmt: skip
        steps.append(step)
    return steps


def agent_project(res: dict) -> str:
    """The path the agent worked in, which Clew's records name: the hand-made
    runner's container mount, or a SAC run's own worktree path (bound at
    its own path; recorded as ``agent_workdir`` by older SAC-driver runs)."""
    if res.get("container_project"):
        return res["container_project"]
    if res.get("launcher") == "sac" and res.get("agent_workdir"):
        return res["agent_workdir"]
    return C_PROJECT


def _moved(value, src: str, dst: str):
    if isinstance(value, str):
        return dst if value == src else value.replace(src + "/", dst + "/")
    if isinstance(value, list):
        return [_moved(v, src, dst) for v in value]
    return value


def relocate(plan: dict, src: str, dst: str = C_PROJECT) -> dict:
    """The plan with every path under the recorded project ``src`` (in step
    argv / cwd / script path and claim file fields) moved under ``dst``."""
    if src == dst:
        return plan
    steps = [{k: (_moved(v, src, dst) if k in ("argv", "cwd", "script_path") else v) for k, v in st.items()}
             for st in plan["steps"]]  # fmt: skip
    claims = [{k: (_moved(v, src, dst) if k in ("file_path", "source_file") else v) for k, v in c.items()}
              for c in plan["claims"]]  # fmt: skip
    return {**plan, "steps": steps, "claims": claims, "relocated_from": src}


def restore_requirements(post_drift: dict | None) -> list[str]:
    """``name==version`` the agent added or changed (stack packages excluded)."""
    reqs = {}
    for key in ("added", "changed"):
        for name, ver in ((post_drift or {}).get(key) or {}).items():
            if isinstance(ver, dict):  # {"from": .., "to": ..}
                ver = ver.get("to") or ver.get("after")
            if ver and not name.lower().startswith(_STACK_PREFIX):
                reqs[name] = f"{name}=={ver}"
    return [reqs[k] for k in sorted(reqs)]


def map_session_ids(text: str | None, sid_map: dict[str, str]) -> str | None:
    """Replace every original session id in ``text`` by its replay id."""
    if not text:
        return text
    return SESSION_ID.sub(lambda m: sid_map.get(m.group(0), m.group(0)), text)


def _plain_keys(keys):
    """Stored ``{".": {"pointer": "/a"}}`` back to the registered ``{".": "/a"}``."""
    if isinstance(keys, str):
        try:
            keys = json.loads(keys)  # stx-allow: STX-IO006
        except ValueError:
            return None
    if not isinstance(keys, dict):
        return keys
    return {k: (v.get("pointer") if isinstance(v, dict) and "pointer" in v else v) for k, v in keys.items()}  # fmt: skip


def claim_kwargs(claim: dict, sid_map: dict[str, str]) -> dict:
    """``scitex_clew.add_claim`` kwargs re-creating an original registration."""
    kw = {
        "file_path": claim["file_path"],
        "claim_type": claim["claim_type"],
        "line_number": claim.get("line_number"),
        "claim_value": claim.get("claim_value"),
        "source_file": map_session_ids(claim.get("source_file"), sid_map),
        "source_session": map_session_ids(claim.get("source_session"), sid_map),
        "claim_id": claim.get("claim_id"),
        "value": claim.get("value"),
        "source_keys": _plain_keys(claim.get("source_keys")),
        "tolerance": claim.get("tolerance"),
    }
    return {k: v for k, v in kw.items() if v is not None}


def external_host_path(path: str, roots: dict[str, Path]) -> Path | None:
    """Host location of an in-container path under one of ``roots``
    (``{container_prefix: host_dir}``, longest prefix wins)."""
    for prefix in sorted(roots, key=len, reverse=True):
        if path == prefix or path.startswith(prefix.rstrip("/") + "/"):
            return roots[prefix] / os.path.relpath(path, prefix)
    return None
