"""Which run (unit) an ``execve`` opens in the E1 truth set.

A unit is the project program a process subtree executes. It is read off the
exec's command line, never from Clew's records:

1. **A project program** opens its own unit, wherever it runs (a pipeline
   step): the script an interpreter is given (``python a.py``), a ``-m``
   module that resolves inside the project (``python -m pkg.mod``, resolved
   from the cwd, which is ``sys.path[0]``), or a project executable.
2. **A project document executed by an out-of-project launcher.** A process
   that is not yet inside any project run, executes code from outside the
   project (``python -m nbconvert --execute nb.ipynb``, ``papermill``,
   ``jupyter execute``, any ``#!python`` console script) AND hands code to a
   worker — a non-shell interpreter below it that names no project program,
   such as the Jupyter kernel ``python -m ipykernel_launcher`` — runs the
   project document it was given: the first command-line operand that is a
   project file this same process READ before writing it. Its whole subtree,
   kernel included, belongs to that run. Inside a project run a launcher
   stays part of that run.

The worker condition separates executors from tools that merely read a
project file (``scitex-dev lint s.py``, ``pip install -r requirements.txt``,
``python -m json.tool data.json``): those spawn no worker and stay outside
any run, as before. ``python -c`` / ``sh -c`` and binaries (``cat``,
``git``) never name a run.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable, Mapping

from ._pathmap import _within

_INTERPRETER = re.compile(
    r"^(python[\d.]*|pypy[\d.]*|bash|sh|dash|zsh|Rscript|julia|perl|ruby|node)$"
)
# shells glue commands together; a shell child is not a code worker
_SHELL = re.compile(r"^(bash|sh|dash|zsh)$")
# interpreter options that consume the next argv element
_OPT_WITH_ARG = {"-W", "-X", "-Q", "-o", "-O"}
_NO_SCRIPT_OPTS = {"-c", "-m", "-e", "--command"}


def _clustered_no_script(arg: str) -> bool:
    """True for a short-option cluster holding a no-script option (``-lic``)."""
    if not arg.startswith("-") or arg.startswith("--") or len(arg) < 3:
        return False
    return any(f"-{ch}" in _NO_SCRIPT_OPTS for ch in arg[1:])


def _shebang_interpreter(exe: str) -> bool:
    """True when ``exe`` is a script whose ``#!`` line names an interpreter.

    Console scripts (``jupyter-nbconvert``, ``papermill``, ``pytest``) are
    Python programs exec'd directly; the kernel resolves the ``#!`` line, so
    the trace shows only the script's own path. Read at scoring time; an exe
    absent there counts as a plain binary (it then names no run by rule 2).
    """
    try:
        with open(exe, "rb") as fh:
            first = fh.readline(256)
    except OSError:
        return False
    if not first.startswith(b"#!"):
        return False
    words = first[2:].decode("utf-8", "replace").split()
    if words and os.path.basename(words[0]) == "env":
        words = [w for w in words[1:] if not w.startswith("-")]
    return bool(words) and bool(_INTERPRETER.match(os.path.basename(words[0])))


class Launch:
    """What one ``execve`` asks to run (paths absolute, as recorded).

    ``script``: the program file (an interpreter's script, or the exe
    itself); ``modules``: for ``-m MOD``, ``MOD.py`` and ``MOD/__main__.py``
    under the cwd; ``operands``: the arguments after the program;
    ``codeless``: a non-shell interpreter given no script file (``-c``,
    ``-m``, stdin), i.e. one that runs code handed to it, such as a kernel.
    """

    __slots__ = ("codeless", "modules", "operands", "script")

    def __init__(self, script=None, modules=(), operands=(), codeless=False):
        self.script: str | None = script
        self.modules: tuple[str, ...] = tuple(modules)
        self.operands: tuple[str, ...] = tuple(operands)
        self.codeless = codeless


def launch(exe: str, argv: list[str], cwd: str, exe_on_disk: str | None = None) -> Launch:  # fmt: skip
    """Parse an exec into a :class:`Launch`.

    ``exe_on_disk`` is where ``exe`` can be read at scoring time (the
    path-mapped exe of a log recorded in a container), for the ``#!`` check.
    """

    def rel(args):
        return (os.path.join(cwd, a) for a in args)

    if not _INTERPRETER.match(os.path.basename(exe)):
        if _shebang_interpreter(exe_on_disk or exe):
            return Launch(exe, operands=rel(argv[1:]))  # as `python <exe> ...`
        return Launch(exe)
    codeless = not _SHELL.match(os.path.basename(exe))
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "-m" and i + 1 < len(argv):
            mod = os.path.join(cwd, *argv[i + 1].split("."))
            return Launch(
                modules=(mod + ".py", os.path.join(mod, "__main__.py")),
                operands=rel(argv[i + 2 :]),
                codeless=codeless,
            )
        if a in _NO_SCRIPT_OPTS or _clustered_no_script(a):
            return Launch(codeless=codeless)
        if a == "--":
            i += 1
            break
        if a in _OPT_WITH_ARG:
            i += 2
            continue
        if a.startswith("-"):
            i += 1
            continue
        break
    if i >= len(argv):
        return Launch(codeless=codeless)
    return Launch(os.path.join(cwd, argv[i]), operands=rel(argv[i + 1 :]))


def _project_file(p: str, root: str) -> bool:
    return _within(p, root) and not os.path.isdir(p)


def exec_unit(
    ln: Launch,
    root: str,
    in_project_run: bool,
    runs_worker: bool,
    canon: Callable[[str], str],
    read_first: Callable[[str], bool],
) -> str | None:
    """The unit this exec opens (canonical path), or None to keep the inherited one.

    ``in_project_run``: the process already belongs to a project unit.
    ``runs_worker``: a code worker runs below this process
    (:func:`worker_parents`). ``read_first(p)``: this process's first access
    to canonical ``p`` was a read. See the module docstring for the rules.
    """
    script = ln.script and canon(ln.script)
    if script and _project_file(script, root):
        return script
    for m in map(canon, ln.modules):  # whichever of MOD.py / MOD/__main__.py ran
        if _project_file(m, root) and read_first(m):
            return m
    if in_project_run or not runs_worker:
        return None
    for op in map(canon, ln.operands):
        if _project_file(op, root) and read_first(op):
            return op
    return None


def worker_parents(
    execs: Iterable[tuple[int, Launch]],
    parent: Mapping[int, int],
    root: str,
    canon: Callable[[str], str],
    first: Mapping[tuple[int, str], str],
) -> set[int]:
    """Pids with a code worker below them: an exec'd non-shell interpreter
    that names no project program (a Jupyter kernel, a ``python -c`` worker).
    A ``-m`` module is a project program only if that process read it.
    """
    out: set[int] = set()
    for pid, ln in execs:
        own = (canon(m) for m in ln.modules)
        if not ln.codeless or any(
            _project_file(m, root) and first.get((pid, m)) == "read" for m in own
        ):
            continue
        p = parent.get(pid)
        while p is not None and p not in out:
            out.add(p)
            p = parent.get(p)
    return out


def first_accesses(events, canon: Callable[[str], str]) -> Mapping[tuple[int, str], str]:  # fmt: skip
    """``{(pid, canonical path): "read" | "write"}``: each process's first access."""
    first: dict[tuple[int, str], str] = {}
    for pid, kind, data in events:
        if kind in ("read", "write"):
            first.setdefault((pid, canon(data[0])), kind)
    return first
