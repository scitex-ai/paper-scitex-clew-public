"""OS-level ground truth for E1: run a command under strace, parse file accesses.

The truth set is what the kernel saw the process tree open, create, rename and
unlink — independent of anything SciTeX or Clew chose to record. See
``docs/study-plans/e1-capture-recall.md`` for the definition and its limits.

Parsing rules (each one learned from the hands-on prototype):

* Flags ``O_WRONLY|O_RDWR|O_CREAT|O_TRUNC`` (and ``creat``) mean *write*.
* A read only counts as an *input* when it happens before the unit's first
  write of that path: the io layer reads its own outputs back for hashing,
  and those read-backs are not inputs.
* ``rename`` moves an output (atomic tmp+rename write) to its final path;
  ``unlink`` of an output drops it (temporary file).
* The script a unit executes has role ``script``, never ``input``.
* Relative paths resolve against the per-pid cwd (``chdir``/``fchdir``,
  inherited across ``clone``/``fork``); ``strace -y`` annotations, when
  present, are authoritative.
* Each executed project script opens a *unit* (its process subtree), so a
  pipeline traced as one command still yields per-step sets; a project
  document run by an out-of-project launcher (``python -m nbconvert
  --execute nb.ipynb``) opens the document's unit, kernel included
  (:mod:`._launch`).
"""

from __future__ import annotations

import fnmatch
import functools
import os
import re
import shlex
import subprocess
from collections import defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path

from ._external import (
    ExternalPolicy,
    external_exclusion,
    interpreter_prefix,
    package_dir,
)
from ._launch import exec_unit, first_accesses, launch, worker_parents
from ._pathmap import PathMap, _within, map_path
from ._strace_lines import _annot, _cunescape, _merged_lines, _ok, _qstr, _split_call
from scripts._shared._subenv import child_env

Item = tuple[str, str]  # (canonical absolute path, role)
Units = dict[str, set[Item]]  # unit (canonical script path) -> items

ROOT_UNIT = "<no-project-script>"

# "?" tells strace to ignore a syscall that does not exist on this arch
# (e.g. open/creat/rename on aarch64) instead of refusing to start.
TRACED_SYSCALLS = (
    "?open",
    "openat",
    "?openat2",
    "?creat",
    "?rename",
    "renameat",
    "?renameat2",
    "?unlink",
    "unlinkat",
    "execve",
    "?execveat",
    "chdir",
    "fchdir",
    "clone",
    "?clone3",
    "?fork",
    "?vfork",
)

DEFAULT_IGNORE: tuple[tuple[str, str], ...] = (
    ("pseudo-fs", "/proc/*"),
    ("pseudo-fs", "/dev/*"),
    ("pseudo-fs", "/sys/*"),
    ("bytecode", "*/__pycache__/*"),
    ("bytecode", "*.pyc"),
    ("interpreter", "*/site-packages/*"),
    ("interpreter", "*/dist-packages/*"),
    ("interpreter", "*/.venv/*"),
    ("vcs", "*/.git/*"),
    ("scitex-state", "*/.scitex/*"),
    # the session dir itself and its CONFIGS/ and logs/ subtrees; a
    # "re:" pattern is a regex (fnmatch's "*" would also cross "/").
    (
        "session-bookkeeping",
        r"re:.*_out/(RUNNING|FINISHED_[^/]+)/[^/]+(/(CONFIGS|logs)(/.*)?)?",
    ),
)

_WRITE_FLAGS = re.compile(r"\bO_(WRONLY|RDWR|CREAT|TRUNC)\b")
_SKIP_FLAGS = re.compile(r"\bO_(DIRECTORY|PATH)\b")


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------


#: What a traced SciTeX/Clew pipeline needs from the caller besides the
#: base allowlist: its store, its state dir, its interpreter setup and the
#: caller's cache locations (a pipeline's matplotlib font cache must stay
#: where the caller keeps it, or the trace gains reads the run never made).
TRACE_ENV_NAMES = (
    "SCITEX_STORE_DSN",
    "SCITEX_DIR",
    "VIRTUAL_ENV",
    "PYTHONPATH",
    "XDG_CACHE_HOME",
    "MPLCONFIGDIR",
)


def trace_run(
    cmd: str | Sequence[str],
    cwd: str | Path,
    log_path: str | Path,
    env: dict[str, str] | None = None,
    strace: str = "strace",
    check: bool = True,
    timeout: float | None = None,
    stdout=None,
    stderr=None,
) -> str:
    """Run ``cmd`` in ``cwd`` under ``strace -f`` and return the log path.

    strace must be the tracer-parent of the command: inside an apptainer
    capsule, call this *inside* the container, not around ``apptainer exec``.

    ``env=None`` gives the command the base allowlist plus
    :data:`TRACE_ENV_NAMES` (scripts/_shared/_subenv.py), never this
    process' whole environment.
    """
    if env is None:
        env = child_env(*TRACE_ENV_NAMES)
    argv = shlex.split(cmd) if isinstance(cmd, str) else list(cmd)
    log_path = str(Path(log_path).resolve())
    Path(log_path).parent.mkdir(parents=True, exist_ok=True)
    full = [
        strace,
        "-f",
        "-qq",
        "-y",
        "-s",
        "4096",
        "-e",
        "trace=" + ",".join(TRACED_SYSCALLS),
        "-o",
        log_path,
        "--",
        *argv,
    ]
    subprocess.run(
        full,
        cwd=str(cwd),
        env=env,
        check=check,
        timeout=timeout,
        stdout=stdout,
        stderr=stderr,
    )
    return log_path


# ---------------------------------------------------------------------------
# Event extraction
# ---------------------------------------------------------------------------


class _Cwd:
    def __init__(self, initial: str):
        self.initial = initial
        self.by_pid: dict[int, str] = {}
        self.parent: dict[int, int] = {}

    def get(self, pid: int) -> str:
        seen = set()
        while pid not in self.by_pid and pid in self.parent and pid not in seen:
            seen.add(pid)
            pid = self.parent[pid]
        return self.by_pid.get(pid, self.initial)

    def resolve(self, pid: int, dirfd: str | None, path: str) -> str:
        if path.startswith("/"):
            return path
        if dirfd is None or dirfd.startswith("AT_FDCWD"):
            ann = _annot(dirfd) if dirfd else None
            if ann:
                self.by_pid[pid] = ann
            base = ann or self.get(pid)
        else:
            base = _annot(dirfd) or self.get(pid)
        return os.path.join(base, path)


def _events(lines: Iterable[str], initial_cwd: str):
    """First pass: ordered (pid, kind, payload) events + parent map."""
    cwd = _Cwd(initial_cwd)
    events: list[tuple[int, str, tuple]] = []
    for pid, body in _merged_lines(lines):
        call = _split_call(body)
        if call is None:
            continue
        name, args, ret = call
        if not _ok(ret):
            continue
        if name in ("clone", "clone3", "fork", "vfork"):
            child = (
                int(re.match(r"\d+", ret).group(0)) if re.match(r"\d+", ret) else None
            )
            if child:
                cwd.parent.setdefault(child, pid)
                if child not in cwd.by_pid:
                    cwd.by_pid[child] = cwd.get(pid)
            continue
        if name == "chdir":
            cwd.by_pid[pid] = os.path.normpath(cwd.resolve(pid, None, _qstr(args[0])))
            continue
        if name == "fchdir":
            ann = _annot(args[0])
            if ann:
                cwd.by_pid[pid] = ann
            continue
        if name in ("open", "creat"):
            path = cwd.resolve(pid, None, _qstr(args[0]) or "")
            flags = args[1] if name == "open" and len(args) > 1 else ""
            kind = "write" if name == "creat" or _WRITE_FLAGS.search(flags) else "read"
            if not _SKIP_FLAGS.search(flags):
                events.append((pid, kind, (_annot(ret) or path,)))
        elif name in ("openat", "openat2"):
            path = cwd.resolve(pid, args[0], _qstr(args[1]) or "")
            flags = args[2] if len(args) > 2 else ""
            if not _SKIP_FLAGS.search(flags):
                kind = "write" if _WRITE_FLAGS.search(flags) else "read"
                events.append((pid, kind, (_annot(ret) or path,)))
        elif name == "rename":
            events.append(
                (
                    pid,
                    "rename",
                    (
                        cwd.resolve(pid, None, _qstr(args[0])),
                        cwd.resolve(pid, None, _qstr(args[1])),
                    ),
                )
            )
        elif name in ("renameat", "renameat2"):
            events.append(
                (
                    pid,
                    "rename",
                    (
                        cwd.resolve(pid, args[0], _qstr(args[1])),
                        cwd.resolve(pid, args[2], _qstr(args[3])),
                    ),
                )
            )
        elif name == "unlink":
            events.append((pid, "unlink", (cwd.resolve(pid, None, _qstr(args[0])),)))
        elif name == "unlinkat":
            if "AT_REMOVEDIR" not in (args[2] if len(args) > 2 else ""):
                events.append(
                    (pid, "unlink", (cwd.resolve(pid, args[0], _qstr(args[1])),))
                )
        elif name in ("execve", "execveat"):
            if name == "execve":
                exe = cwd.resolve(pid, None, _qstr(args[0]) or "")
                argv_tok = args[1]
            else:
                exe = cwd.resolve(pid, args[0], _qstr(args[1]) or "")
                argv_tok = args[2]
            argv = [_cunescape(a) for a in re.findall(r'"((?:[^"\\]|\\.)*)"', argv_tok)]
            events.append((pid, "exec", (exe, argv, cwd.get(pid))))
    return events, cwd.parent


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


def _canon(p: str) -> str:
    return os.path.realpath(p)


class _UnitState:
    def __init__(self):
        self.inputs: set[str] = set()
        self.outputs: set[str] = set()
        self.written: set[str] = set()
        self.scripts: set[str] = set()

    def read(self, p):
        if p not in self.written:
            self.inputs.add(p)

    def write(self, p):
        self.written.add(p)
        self.outputs.add(p)

    def rename(self, a, b):
        moved = {p for p in self.outputs if _within(p, a)}
        for p in moved:
            self.outputs.discard(p)
            new = b + p[len(a) :]
            self.outputs.add(new)
            self.written.add(new)
        if not moved:  # a pre-existing file renamed into place: b is produced
            self.write(b)

    def unlink(self, p):
        self.outputs.discard(p)

    def items(self) -> set[Item]:
        out = {(p, "script") for p in self.scripts}
        out |= {(p, "input") for p in self.inputs - self.scripts}
        out |= {(p, "output") for p in self.outputs}
        return out


def _exclusion(
    path: str, role: str, root: str, patterns, external: ExternalPolicy
) -> str | None:
    if not _within(path, root):
        # outside the root only a READ can be a truth item (an external
        # input); writes there are never outputs, scripts there never units
        if role != "input":
            return f"outside-project-{role}"
        why = external_exclusion(path, root, external)
        if why:
            return why
    for rule, pat in patterns:
        hit = (
            re.fullmatch(pat[3:], path)
            if pat.startswith("re:")
            else fnmatch.fnmatchcase(path, pat)
        )
        if hit:
            return f"{rule}:{pat}"
    if os.path.isdir(path):
        return "directory"
    return None


def parse_strace_detailed(
    log: str | Path,
    project_root: str | Path,
    ignore: Iterable[str] | None = None,
    cwd: str | Path | None = None,
    use_default_ignore: bool = True,
    path_map: PathMap | None = None,
    environ: dict[str, str] | None = None,
) -> tuple[Units, dict[tuple[str, str, str], str]]:
    """Like :func:`parse_strace` but also returns excluded (unit, path, role) -> rule.

    ``environ`` (default ``os.environ``) supplies the external-input overrides
    ``SCITEX_CLEW_EXTERNAL_{INCLUDE,EXCLUDE,CAPTURE}`` and temp/SciTeX dirs
    (:class:`._external.ExternalPolicy`).
    """
    root = _canon(str(project_root))
    patterns = list(DEFAULT_IGNORE) if use_default_ignore else []
    patterns += [("user", p) for p in (ignore or ())]
    with open(log, encoding="utf-8", errors="surrogateescape") as fh:
        events, parent = _events(fh, str(Path(cwd or root).resolve()))

    @functools.cache
    def canon(p: str) -> str:
        return _canon(map_path(p, path_map))

    first = first_accesses(events, canon)
    launches = {
        i: launch(data[0], data[1], data[2], exe_on_disk=map_path(data[0], path_map))
        for i, (_, kind, data) in enumerate(events)
        if kind == "exec"
    }
    with_worker = worker_parents(
        ((events[i][0], ln) for i, ln in launches.items()), parent, root, canon, first
    )
    unit_of: dict[int, str] = {}
    states: dict[str, _UnitState] = defaultdict(_UnitState)
    interpreters: set[str] = set()
    packages: set[str] = set()
    for i, (pid, kind, data) in enumerate(events):
        if pid not in unit_of:
            unit_of[pid] = unit_of.get(parent.get(pid, -1), ROOT_UNIT)
        if kind == "exec":
            exe = map_path(data[0], path_map)
            # sys.prefix (exe as invoked, e.g. a venv) and base_prefix (resolved)
            interpreters |= {p for p in map(interpreter_prefix, (exe, _canon(exe))) if p}  # fmt: skip
            unit = exec_unit(
                launches[i],
                root,
                in_project_run=unit_of[pid] != ROOT_UNIT,
                runs_worker=pid in with_worker,
                canon=canon,
                read_first=lambda p, pid=pid: first.get((pid, p)) == "read",
            )
            if unit:
                unit_of[pid] = unit
                states[unit].scripts.add(unit)
            continue
        st = states[unit_of[pid]]
        paths = [canon(p) for p in data]
        if kind == "read" and package_dir(paths[0]):
            packages.add(package_dir(paths[0]))
        getattr(st, kind)(*paths)

    external = ExternalPolicy.from_env(
        environ, interpreter_prefixes=interpreters, package_dirs=packages
    )
    units: Units = {}
    excluded: dict[tuple[str, str, str], str] = {}
    for unit, st in states.items():
        for path, role in st.items():
            why = _exclusion(path, role, root, patterns, external)
            if why:
                excluded[(unit, path, role)] = why
            else:
                units.setdefault(unit, set()).add((path, role))
    return units, excluded


def parse_strace(
    log: str | Path,
    project_root: str | Path,
    ignore: Iterable[str] | None = None,
    cwd: str | Path | None = None,
    path_map: PathMap | None = None,
) -> Units:
    """Parse an ``strace -f`` log into {unit: {(path, role)}}.

    ``unit`` is the canonical path of the project script whose process
    subtree made the access (``ROOT_UNIT`` for accesses outside any project
    script). ``role`` is ``input``, ``output`` or ``script``. Paths are
    canonical (``realpath``) and restricted to ``project_root``; ``ignore``
    adds fnmatch patterns (matched against the absolute path) to
    :data:`DEFAULT_IGNORE`. ``cwd`` is the traced command's initial working
    directory (default ``project_root``). ``path_map`` (see
    :func:`._pathmap.parse_path_map`) rewrites recorded-side prefixes to host
    prefixes for logs recorded elsewhere, e.g. inside a container.
    """
    return parse_strace_detailed(
        log, project_root, ignore=ignore, cwd=cwd, path_map=path_map
    )[0]
