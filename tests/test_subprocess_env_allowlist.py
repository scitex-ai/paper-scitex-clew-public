"""No paper code hands its whole environment to a child process.

Lesson 2026-11-18: ``subprocess.run(..., env=os.environ)`` (or a copy, or a
scrubbed copy) gives the child every token and DSN of the operator's shell,
and a failing call prints them. Children get an explicit allowlist instead
(``scripts/_shared/_subenv.py::child_env``). This AST check scans every paper
Python file under ``scripts/`` and ``tests/`` and fails on:

* ``env=<expr>`` (any call) whose expression contains ``os.environ`` itself
  or a copy of it: ``os.environ.copy()``, ``dict(os.environ)``,
  ``copy.copy(os.environ)``, ``{**os.environ, ...}``, ``os.environ | {...}``,
  or a comprehension over ``os.environ`` / ``.items()`` / ``.keys()`` (the
  scrub-then-pass pattern);
* such a copy bound to a name that is then passed as ``env=``, as the env
  argument of ``os.exec*e`` / ``os.spawn*e``, or returned (an env builder).

In-process uses (``os.environ.get``, ``os.environ[...]``, save/restore,
``mock.patch.dict(os.environ, ...)``) are not child environments and pass.

Excluded, by path:

* ``scripts/harness/to_home/`` -- solver-facing material: SAC copies it into
  each solver's $HOME, so its bytes are part of the experimental condition
  and are not paper harness code (it is never executed by the paper's side).

Excluded, by file, with the reason the child must see the parent's
environment unchanged (each is reviewed here, not waived by a comment):

* ``scripts/_runner/container/netgw.py`` -- a transparent exec wrapper like
  ``unshare``/``strace``, run INSIDE ``apptainer --containall --cleanenv``:
  its own environment is exactly the host's explicit ``--env`` /
  ``--env-file`` allowlist (scripts/_runner/_run.py::apptainer_argv), and its
  child is the agent, which needs every one of those names (including the
  run's one model key, whose name netgw does not know). It only adds the
  proxy variables.

Excluded, by (file, callee): ``env=`` keywords that are an in-process mapping
the callee only READS, never a child environment:

* ``emit_run_manifest.py`` ``build_manifest(env=os.environ)`` -- reads named
  launcher keys (SLURM/SIF/cohort) into the run manifest; spawns nothing.
"""

from __future__ import annotations

import ast
import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCAN_ROOTS = ("scripts", "tests")
EXCLUDED_DIRS = ("scripts/harness/to_home/",)
EXCLUDED_PARTS = {"externals", "__pycache__", ".venv", "node_modules"}
EXCLUDED_FILES = {"scripts/_runner/container/netgw.py"}
#: (file, callee) pairs whose ``env=`` is an in-process mapping to READ, not a
#: child environment (see the module docstring).
IN_PROCESS_ENV_READERS = {
    ("scripts/cohorts/_shared/verify/emit_run_manifest.py", "build_manifest"),
}

_EXEC_ENV = {
    "execve", "execle", "execlpe", "execvpe",
    "spawnve", "spawnle", "spawnlpe", "spawnvpe",
}  # fmt: skip


def _is_environ(node: ast.AST) -> bool:
    """``os.environ`` or a bare ``environ`` (``from os import environ``)."""
    if isinstance(node, ast.Attribute):
        return (
            node.attr == "environ"
            and isinstance(node.value, ast.Name)
            and node.value.id == "os"
        )
    return isinstance(node, ast.Name) and node.id == "environ"


def _iterates_environ(it: ast.AST) -> bool:
    if _is_environ(it):
        return True
    return (
        isinstance(it, ast.Call)
        and isinstance(it.func, ast.Attribute)
        and it.func.attr in {"items", "keys"}
        and _is_environ(it.func.value)
    )


def _env_copies(expr: ast.AST) -> list[ast.AST]:
    """Nodes inside ``expr`` that are os.environ itself or a copy of it.

    ``os.environ.get(...)`` / ``os.environ[...]`` read ONE named value and
    are allowed; a bare ``os.environ`` anywhere else is the whole mapping.
    """
    parents: dict[ast.AST, ast.AST] = {}
    for p in ast.walk(expr):
        for c in ast.iter_child_nodes(p):
            parents[c] = p
    hits: list[ast.AST] = []
    for n in ast.walk(expr):
        if _is_environ(n):
            par = parents.get(n)
            if isinstance(par, ast.Attribute) and par.attr not in {"copy"}:
                continue  # os.environ.get / .items handled below
            if isinstance(par, ast.Subscript) and par.value is n:
                continue  # os.environ["NAME"]
            if isinstance(par, ast.Compare) and n in par.comparators:
                continue  # "NAME" in os.environ
            hits.append(n)
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            if n.func.attr == "copy" and _is_environ(n.func.value):
                hits.append(n)
        if isinstance(n, (ast.DictComp, ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            if any(_iterates_environ(g.iter) for g in n.generators):
                hits.append(n)
    return hits


def _env_values(call: ast.Call) -> list[ast.AST]:
    """The environment argument(s) of a call: ``env=``, or os.exec*e's last."""
    out = [kw.value for kw in call.keywords if kw.arg == "env"]
    f = call.func
    if (
        isinstance(f, ast.Attribute)
        and f.attr in _EXEC_ENV
        and isinstance(f.value, ast.Name)
        and f.value.id == "os"
        and call.args
    ):
        out.append(call.args[-1])
    return out


def _callee(call: ast.Call) -> str | None:
    f = call.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)


def _is_foreign_call(v: ast.AST) -> bool:
    """A call other than a copy (``dict(...)``, ``copy.copy``, ``x.copy()``)."""
    return isinstance(v, ast.Call) and _callee(v) not in {"dict", "copy", "deepcopy"}


def _names_in(expr: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(expr) if isinstance(n, ast.Name)}


def _scopes(tree: ast.Module):
    yield tree
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield n


def _own_nodes(scope: ast.AST):
    """Nodes of ``scope`` not inside a nested function definition."""
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        n = stack.pop()
        yield n
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            stack.extend(ast.iter_child_nodes(n))


def violations(source: str, filename: str = "<src>") -> list[str]:
    """``file:line: message`` for every whole-environment child env."""
    tree = ast.parse(source, filename=filename)
    found: set[tuple[int, str]] = set()
    for scope in _scopes(tree):
        nodes = list(_own_nodes(scope))
        tainted: dict[str, int] = {}
        for n in nodes:
            targets, value = [], None
            if isinstance(n, ast.Assign):
                targets, value = n.targets, n.value
            elif isinstance(n, (ast.AnnAssign, ast.NamedExpr)) and n.value is not None:
                targets, value = [n.target], n.value
            if value is not None and _env_copies(value):
                for t in targets:
                    if isinstance(t, ast.Name):
                        tainted[t.id] = n.lineno
        for n in nodes:
            if isinstance(n, ast.Call):
                if (filename, _callee(n)) in IN_PROCESS_ENV_READERS:
                    continue
                for v in _env_values(n):
                    if _env_copies(v):
                        found.add((v.lineno, "child env built from os.environ"))
                    for name in _names_in(v) & tainted.keys():
                        found.add((v.lineno, f"child env {name!r} copied from os.environ (line {tainted[name]})"))  # fmt: skip
            elif isinstance(n, ast.Return) and n.value is not None:
                # an env builder returns the mapping itself (not the result
                # of a call that merely used it: that call is checked above)
                v = n.value
                if isinstance(v, ast.Name) and v.id in tainted:
                    found.add((n.lineno, f"returns {v.id!r} copied from os.environ (line {tainted[v.id]})"))  # fmt: skip
                elif not _is_foreign_call(v) and _env_copies(v):
                    found.add((n.lineno, "returns a copy of os.environ"))
    return [f"{filename}:{ln}: {msg}" for ln, msg in sorted(found)]


def _paper_files() -> list[Path]:
    files = []
    for root in SCAN_ROOTS:
        for p in sorted((REPO_ROOT / root).rglob("*.py")):
            rel = p.relative_to(REPO_ROOT).as_posix()
            if EXCLUDED_PARTS & set(p.relative_to(REPO_ROOT).parts):
                continue
            if rel.startswith(EXCLUDED_DIRS) or rel in EXCLUDED_FILES:
                continue
            files.append(p)
    return files


# --------------------------------------------------------------------------
# positive controls: the checker must flag every known bad shape
# --------------------------------------------------------------------------

_BAD = {
    "direct": "subprocess.run(['x'], env=os.environ)",
    "copy_kw": "subprocess.run(['x'], env=os.environ.copy())",
    "dict_kw": "subprocess.run(['x'], env=dict(os.environ))",
    "spread_kw": "subprocess.run(['x'], env={**os.environ, 'A': '1'})",
    "union_kw": "subprocess.run(['x'], env=os.environ | {'A': '1'})",
    "copy_var": "e = os.environ.copy()\ne['A'] = '1'\nsubprocess.run(['x'], env=e)",
    "scrub_var": "e = {k: v for k, v in os.environ.items() if k != 'T'}\nsubprocess.Popen(['x'], env=e)",  # fmt: skip
    "ifexp": "subprocess.run(['x'], env=e if e is not None else os.environ.copy())",
    "builder": "def mk():\n    e = dict(os.environ)\n    e['A'] = '1'\n    return e",
    "execve": "os.execve('/bin/x', ['x'], os.environ)",
    "asyncio": "async def f():\n    await asyncio.create_subprocess_exec('x', env=dict(os.environ))",
    "from_os": "from os import environ\nsubprocess.run(['x'], env=environ)",
}

_GOOD = {
    "allowlist": "subprocess.run(['x'], env=child_env('PGHOST'))",
    "named_value": "subprocess.run(['x'], env={'HOME': os.environ.get('HOME', '/')})",
    "subscript": "subprocess.run(['x'], env={'PATH': os.environ['PATH']})",
    "restore": "saved = dict(os.environ)\nos.environ.clear()\nos.environ.update(saved)",
    "patch": "env = {k: v for k, v in os.environ.items() if k != 'X'}\nwith mock.patch.dict(os.environ, env, clear=True):\n    pass",  # fmt: skip
    "no_env": "subprocess.run(['git', 'status'])",
    "by_name": "e = {k: os.environ[k] for k in NAMES if k in os.environ}\nsubprocess.run(['x'], env=e)",
}


@pytest.mark.parametrize("name", sorted(_BAD))
def test_checker_flags_known_bad_shape(name):
    # Arrange
    src = textwrap.dedent(_BAD[name])
    # Act
    got = violations(src, f"<{name}>")
    # Assert
    assert got, f"checker missed the {name!r} shape"


@pytest.mark.parametrize("name", sorted(_GOOD))
def test_checker_accepts_named_or_in_process_use(name):
    # Arrange
    src = textwrap.dedent(_GOOD[name])
    # Act
    got = violations(src, f"<{name}>")
    # Assert
    assert got == []


def test_scan_covers_the_harness_and_the_tests():
    # Arrange
    must = {
        "scripts/_sac_runner/_proc.py",
        "scripts/_runner/_run.py",
        "tests/conftest.py",
        "scripts/_shared/_subenv.py",
    }
    # Act
    rels = {p.relative_to(REPO_ROOT).as_posix() for p in _paper_files()}
    # Assert
    assert must <= rels and len(rels) > 200


def test_paper_code_passes_no_whole_environment_to_children():
    # Arrange
    files = _paper_files()
    # Act
    bad = [
        v
        for p in files
        for v in violations(p.read_text(), p.relative_to(REPO_ROOT).as_posix())
    ]
    # Assert
    assert bad == [], "use scripts/_shared/_subenv.py::child_env:\n" + "\n".join(bad)
