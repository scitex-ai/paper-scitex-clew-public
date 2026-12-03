#!/usr/bin/env python3
"""Guard the repo-root anchor SSoT and every producer that depends on it.

INCIDENT (measured 2026-07-28)
------------------------------
Eleven files carried the identical expression

    PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

which means "two directory levels up". ``scripts/register_claims.py`` sits at
depth 1 so it landed on the repo root; the ten experiment producers under
``scripts/clew_demos/`` and ``scripts/scitex_packages/`` sit at depth 2 so they
landed on ``<repo>/scripts``. Re-running
``scripts/clew_demos/exp_07_grouper_dedup.py`` wrote its ``summary.json`` to
``<repo>/scripts/data/exp_07_grouper_dedup/`` while printing
``EXP-07 VERDICT: PASS`` and exiting 0. The manuscript's claims point at
``<repo>/data/...``, so the producers passed loudly while producing nothing
anyone reads.

SSoT
----
``scripts/_shared/_paths.py::project_root`` — searches UPWARD for a project
marker (``.git``, then ``pyproject.toml``), honouring
``$PAPER_SCITEX_CLEW_ROOT`` first, and RAISES rather than guessing.

WHY THIS FILE WAS REWRITTEN (three refutations, all measured 2026-07-29)
-----------------------------------------------------------------------
The first version of this guard was green while the defect it exists to stop
was re-introducible:

R1 THE GATE WAS EVADABLE. It matched the forbidden idiom as SOURCE TEXT
   against two literal spellings. Spelling the same anchor across two
   statements --

       _HERE = os.path.abspath(__file__)
       PROJECT_ROOT = os.path.dirname(os.path.dirname(_HERE))

   -- put ``<repo>/scripts`` back into a producer with the full suite green.
   Of six spellings that all mean "count parents", the substring gate plus the
   ``.parents[N]`` AST gate caught two. The gate is now STRUCTURAL: it walks
   the AST, resolves simple local assignments, and measures how many directory
   levels an expression climbs *however it is spelled*. See
   ``test_the_gate_catches_every_spelling_of_the_defect``, which feeds it all
   six and asserts each one is red.

R2 THE BEHAVIOURAL GATE WAS INCOMPLETE AND SILENTLY SO. It listed eight
   producers by hand while the migration touched ten; ``exp_01``, ``exp_08``
   and ``exp_meta_self_verification`` compute their anchor INSIDE ``main()``,
   so a module-attribute read could not see them and nobody noticed. Producers
   are now DISCOVERED from the two producer directories, an anchor the probe
   cannot read is a FAILURE naming the file (never a silent skip), and the
   probe recovers a function-local anchor by re-executing the producer's own
   assignment statements in its own real module namespace.

R3 THE SCAN GATES COULD PASS VACUOUSLY. They iterated a dynamically discovered
   file list and never asserted it was non-empty; against an empty
   ``scripts/`` tree they passed in 0.09 s. Every discovered set now has an
   asserted floor.

R4 A LIVE DEFECT NO GATE SAW. ``exp_06_figrecipe_separation.py`` had
   ``OUTDIR = Path("data/exp_06_figrecipe_separation")`` — cwd-relative, no
   anchor at all — so ``register_claims.py`` could not find its summary and
   two claims were silently skipped. Anchoring on the caller's cwd is the same
   loud-pass defect class as anchoring on the file's depth, so the gate now
   forbids it too (``test_no_script_anchors_a_project_path_on_the_cwd``).

No mocks, no monkeypatch (STX-NM002). The producers are imported for real from
their real paths, in a subprocess, from a cwd OUTSIDE the repository and with
``$PAPER_SCITEX_CLEW_ROOT`` explicitly unset — so neither a cwd-anchored
resolver nor an ambient env var can make a depth bug pass.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from scripts._shared._subenv import child_env

REPO_ROOT = next(
    p
    for p in Path(__file__).resolve().parents
    if (p / "scripts" / "_shared" / "_paths.py").is_file()
)
SCRIPTS_DIR = REPO_ROOT / "scripts"
PATHS_MODULE = SCRIPTS_DIR / "_shared" / "_paths.py"
ROOT_ENV = "PAPER_SCITEX_CLEW_ROOT"

# ---------------------------------------------------------------------------
# Producer discovery (R2). Nothing here is hand-listed: every top-level module
# in these directories is an experiment producer and must be covered.
# ---------------------------------------------------------------------------

PRODUCER_DIRS = ("scripts/clew_demos", "scripts/scitex_packages")

#: The names a producer may use for the directory it writes results into.
#: Checked in order; the first one the file assigns is the one probed.
ANCHOR_ATTR_CANDIDATES = ("OUTPUT_DIR", "OUTDIR", "OUT_DIR", "DATA_OUTPUT_DIR")

#: Output anchors OUTSIDE the producer directories, still writing under
#: ``<repo>/data/``. (module path relative to the repo root, attribute)
EXTRA_OUTPUT_ANCHORS = [("scripts/cohorts/shared/_finalize_batch2.py", "DATA")]

#: Anchors that must resolve to the repository root itself.
REPO_ROOT_ANCHORS = [
    ("scripts/cohorts/shared/_build_summary.py", "ROOT"),
    ("scripts/_calc_score/_common.py", "REPO_ROOT"),
    ("scripts/_experiment_v2/sample_manifest.py", "REPO"),
]

#: Floors for the dynamically discovered sets (R3). A gate that iterates an
#: empty list is not a gate; these numbers are the measured sizes on
#: 2026-07-29 (11 producers, 109 scanned files) rounded down. They exist to
#: catch a discovery bug, not to be exact -- raise them, never lower them.
MIN_PRODUCERS = 11
MIN_SCANNED_FILES = 90

# Vendored template shipped into agent workdirs, the synthetic E2 probe
# projects and the synthetic E5 project template (each copied to /work/project
# and run in the solver image as its own repository): all have their OWN
# project root and must NOT be rewritten to this repository's root.
SKIP_SUBTREES = ("scripts/harness/to_home/", "scripts/_batch_eval/probes/",
                 "scripts/_cost_eval/synth_project/")  # fmt: skip

# The ONE file this migration could not touch. ``scripts/register_claims.py``
# is 911 lines -- already past the repo's 512-line-per-file cap BEFORE this
# work started -- so the pre-tool-use line-limit hook refuses every edit to it
# until it is split into modules. Its anchor is CORRECT today (the file sits at
# depth 1, so "two levels up" happens to land on the repo root) but it is the
# same expression that sent ten sibling producers to <repo>/scripts/data/, i.e.
# correct by luck. ``test_known_blocked_exemption_has_not_expired`` below makes
# this exemption SELF-EXPIRING: the moment the file drops under the cap, that
# test goes red and forces the migration.
#: Files the line-limit hook blocks, and which are therefore exempt from the
#: anchor gate until they can be edited. EMPTY as of 2026-08-19: PR #217 split
#: scripts/register_claims.py from 894 to 104 lines, which retired the only
#: entry -- exactly as test_known_blocked_exemption_has_not_expired predicted.
KNOWN_BLOCKED: set[str] = set()
LINE_CAP = 512

# ---------------------------------------------------------------------------
# The structural gate's vocabulary (R1)
# ---------------------------------------------------------------------------

#: Calls that hand back the same location they were given.
_PASSTHROUGH_FUNCS = frozenset(
    {"abspath", "realpath", "normpath", "fspath", "str", "Path", "PurePath"}
)
#: Methods that hand back the same location they were called on.
_PASSTHROUGH_METHODS = frozenset({"resolve", "absolute", "expanduser"})

#: A name that claims to hold a project/repository root. Assigning a COUNTED
#: location to one of these is the defect, at any depth.
_ROOT_NAME_RE = re.compile(r"^_*(?:PROJECT|PROJ|REPO|GIT)?_*(?:ROOT|REPO|BASE_?DIR)_*$")

#: Top-level directories of THIS project. Appending one of these to a counted
#: location, or naming one from a bare relative literal, is a project path
#: being derived from something that is not a fact about the project.
_PROJECT_TOP_DIRS = frozenset({"data", "paper", "figures", "scripts"})

#: ``.parents[0]`` / ``.parent`` is the file's own directory and
#: ``.parents[1]`` / ``.parent.parent`` its parent -- the two hops a sys.path
#: shim needs to reach a sibling package, and the deepest legitimate climb in
#: this repository (8 sites, all sys.path shims, measured 2026-07-29). Climbing
#: further can only be reaching for the project root, which must go through the
#: SSoT instead.
MAX_ALLOWED_CLIMB = 2


def _load(module_path: Path):
    """Import a module by absolute path, for real (no mocks)."""
    spec = importlib.util.spec_from_file_location(module_path.stem, module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def paths_mod():
    """The real SSoT module, loaded from its real path."""
    return _load(PATHS_MODULE)


@pytest.fixture
def set_root_env():
    """Set the REAL ``$PAPER_SCITEX_CLEW_ROOT`` and restore it on teardown."""
    saved = os.environ.get(ROOT_ENV)

    def _set(value: str) -> None:
        os.environ[ROOT_ENV] = value

    yield _set

    if saved is None:
        os.environ.pop(ROOT_ENV, None)
    else:
        os.environ[ROOT_ENV] = saved


@pytest.fixture
def orphan_file(tmp_path):
    """A real .py file with no project marker at or above it."""
    path = tmp_path / "nested" / "deep" / "orphan.py"
    path.parent.mkdir(parents=True)
    path.write_text("# no project marker above me\n")
    return path


@pytest.fixture
def not_found_message(paths_mod, orphan_file):
    """The real exception text raised for an unanchorable start path."""
    with pytest.raises(paths_mod.ProjectRootNotFound) as excinfo:
        paths_mod.project_root(orphan_file)
    return str(excinfo.value)


# ---------------------------------------------------------------------------
# 1. The helper's own contract
# ---------------------------------------------------------------------------


def test_project_root_finds_this_repo_from_a_deep_producer(paths_mod):
    # Arrange
    deep = SCRIPTS_DIR / "clew_demos" / "exp_07_grouper_dedup.py"
    # Act
    resolved = paths_mod.project_root(deep)
    # Assert
    assert resolved == REPO_ROOT


def test_project_root_is_depth_independent(paths_mod):
    """The whole point: two files at different depths get the SAME root."""
    # Arrange
    shallow = SCRIPTS_DIR / "calc_score.py"
    deep = SCRIPTS_DIR / "cohorts" / "_shared" / "verify" / "verify.py"
    # Act
    both = {paths_mod.project_root(shallow), paths_mod.project_root(deep)}
    # Assert
    assert both == {REPO_ROOT}


def test_primary_marker_exists_and_may_be_a_file_in_a_worktree(paths_mod):
    """In a linked worktree ``.git`` is a FILE; ``.is_dir()`` would miss it."""
    # Arrange
    marker = REPO_ROOT / paths_mod.PRIMARY_MARKER
    # Act
    exists = marker.exists()
    # Assert
    assert exists, f"{marker} must exist for the marker search to be meaningful"


def test_project_root_raises_instead_of_guessing(paths_mod, orphan_file):
    """No silent fallback to cwd or to a counted parent."""
    # Arrange
    expected = paths_mod.ProjectRootNotFound
    # Act
    raised = pytest.raises(expected)
    # Assert
    with raised:
        paths_mod.project_root(orphan_file)


def test_failure_message_names_the_start_path(not_found_message, orphan_file):
    # Arrange
    start_dir = str(orphan_file.parent)
    # Act
    message = not_found_message
    # Assert
    assert start_dir in message, f"message must name the start path; got: {message}"


def test_failure_message_names_the_primary_marker(not_found_message, paths_mod):
    # Arrange
    marker = paths_mod.PRIMARY_MARKER
    # Act
    message = not_found_message
    # Assert
    assert marker in message, f"message must name {marker!r}; got: {message}"


def test_failure_message_names_the_fallback_marker(not_found_message, paths_mod):
    # Arrange
    marker = paths_mod.FALLBACK_MARKER
    # Act
    message = not_found_message
    # Assert
    assert marker in message, f"message must name {marker!r}; got: {message}"


def test_env_override_wins_when_it_names_a_directory(paths_mod, tmp_path, set_root_env):
    # Arrange
    set_root_env(str(tmp_path))
    # Act
    resolved = paths_mod.project_root(SCRIPTS_DIR / "calc_score.py")
    # Assert
    assert resolved == tmp_path.resolve()


def test_env_override_is_ignored_when_it_is_not_a_directory(paths_mod, set_root_env):
    """scitex_config's .env autoloader is known to pass the literal "$(pwd)"."""
    # Arrange
    set_root_env("$(pwd)")
    # Act
    resolved = paths_mod.project_root(SCRIPTS_DIR / "calc_score.py")
    # Assert
    assert resolved == REPO_ROOT


def test_env_var_name_matches_the_repo_convention(paths_mod):
    # Arrange
    expected = ROOT_ENV
    # Act
    actual = paths_mod.PROJECT_ROOT_ENV
    # Assert
    assert actual == expected


def test_exactly_one_shared_paths_module_exists_under_scripts():
    """The bootstrap marker ``<dir>/_shared/_paths.py`` must be unambiguous."""
    # Arrange
    expected = [Path("scripts/_shared/_paths.py")]
    # Act
    found = sorted(
        p.relative_to(REPO_ROOT) for p in SCRIPTS_DIR.rglob("_shared/_paths.py")
    )
    # Assert
    assert found == expected, (
        "producers bootstrap by searching upward for `_shared/_paths.py`; a "
        f"second copy makes that search ambiguous. Found: {found}"
    )


# ---------------------------------------------------------------------------
# 2. Producer output dirs must not escape <repo>/data/  (R2, R3)
# ---------------------------------------------------------------------------


def _assigned_names(path: Path) -> set[str]:
    """Every simple name this file assigns, at ANY nesting level.

    Module scope is not privileged: three producers compute their output
    directory inside ``main()``, and the point of R2 is that such an anchor
    must be covered rather than invisible.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return set()
    return {
        target.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }


def _discover_producers() -> list[tuple[str, str | None]]:
    """Every experiment producer, paired with the anchor name it assigns.

    The attribute is ``None`` when the file assigns none of
    ``ANCHOR_ATTR_CANDIDATES``; that is reported as a FAILURE naming the file,
    not dropped, so a producer can never leave the covered set quietly.
    """
    discovered: list[tuple[str, str | None]] = []
    for directory in PRODUCER_DIRS:
        for path in sorted((REPO_ROOT / directory).glob("*.py")):
            if path.name.startswith("__"):
                continue
            names = _assigned_names(path)
            attr = next((c for c in ANCHOR_ATTR_CANDIDATES if c in names), None)
            discovered.append((path.relative_to(REPO_ROOT).as_posix(), attr))
    return discovered


DISCOVERED_PRODUCERS = _discover_producers()
OUTPUT_ANCHORS = DISCOVERED_PRODUCERS + [
    (rel, attr) for rel, attr in EXTRA_OUTPUT_ANCHORS
]

_PROBE = textwrap.dedent(
    """
    import ast
    import importlib.util
    import os
    import sys

    path = os.path.abspath(sys.argv[1])
    attr = sys.argv[2]

    # CPython puts a script's own directory on sys.path[0]. Producers with a
    # sibling package (exp_08_mcp_coverage/) rely on that, so the probe
    # reproduces it -- otherwise the import fails for a reason that has
    # nothing to do with anchors.
    sys.path.insert(0, os.path.dirname(path))

    spec = importlib.util.spec_from_file_location("_probe", path)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except SystemExit:
        pass

    if hasattr(module, attr):
        print("ANCHOR:" + str(getattr(module, attr)))
        raise SystemExit(0)

    # Function-local anchor (computed inside main()). Re-execute the file's
    # OWN assignment statements, in dependency order, inside its OWN real
    # module namespace. Nothing is stubbed or reimplemented -- these are the
    # producer's own lines, run for real.
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())

    assigns = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name):
                assigns.setdefault(target.id, node)

    namespace = dict(module.__dict__)
    needed = []
    seen = set()

    def want(name):
        if name in seen:
            return
        seen.add(name)
        node = assigns.get(name)
        if node is None:
            return
        for sub in ast.walk(node.value):
            if isinstance(sub, ast.Name) and sub.id not in namespace:
                want(sub.id)
        needed.append(node)

    want(attr)
    if not needed:
        raise SystemExit("no assignment to " + attr + " anywhere in " + path)

    recovered = ast.Module(body=needed, type_ignores=[])
    ast.fix_missing_locations(recovered)
    exec(compile(recovered, path, "exec"), namespace)
    print("ANCHOR:" + str(namespace[attr]))
    """
)


def _resolve_in_subprocess(rel_path: str, attr: str) -> str:
    """Import the real producer and read ``attr``, under hostile conditions.

    cwd is ``/`` and ``$PAPER_SCITEX_CLEW_ROOT`` is removed, so a cwd-anchored
    resolver (the other way to get this wrong) fails loudly here instead of
    passing because the suite happened to run from the repo root.
    """
    env = child_env(extra={ROOT_ENV: None, "MPLBACKEND": "Agg"})
    proc = subprocess.run(
        [sys.executable, "-c", _PROBE, str(REPO_ROOT / rel_path), attr],
        capture_output=True,
        text=True,
        cwd="/",
        env=env,
        check=False,
    )
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("ANCHOR:")]
    if not lines:
        pytest.fail(
            f"could not resolve {rel_path}:{attr}. An anchor this guard cannot "
            "READ is an anchor this guard cannot CHECK, which is how three "
            "producers sat uncovered while the suite was green -- so this is a "
            "failure, never a skip.\n"
            f"stdout tail: {proc.stdout[-800:]}\nstderr tail: {proc.stderr[-1_500:]}"
        )
    return lines[-1][len("ANCHOR:") :]


def test_producer_discovery_is_not_vacuous():
    """R3: a gate that iterates an empty list passes without checking anything."""
    # Arrange
    floor = MIN_PRODUCERS
    # Act
    found = len(DISCOVERED_PRODUCERS)
    # Assert
    assert found >= floor, (
        f"only {found} producers discovered under {PRODUCER_DIRS}, expected at "
        f"least {floor}. Discovery is broken -- the behavioural gate below is "
        "checking almost nothing."
    )


@pytest.mark.parametrize(
    ("rel_path", "attr"), DISCOVERED_PRODUCERS, ids=[r for r, _ in DISCOVERED_PRODUCERS]
)
def test_every_discovered_producer_declares_an_output_anchor(rel_path, attr):
    """R2: a producer with no recognised anchor name must not vanish quietly."""
    # Arrange
    candidates = ANCHOR_ATTR_CANDIDATES
    # Act
    declared = attr
    # Assert
    assert declared is not None, (
        f"{rel_path} assigns none of {candidates}, so nothing in this file "
        "asserts where it writes. Name its output directory with one of those "
        "(anchored on `project_root(__file__)`), or move the file out of "
        f"{PRODUCER_DIRS}."
    )


@pytest.mark.parametrize(
    ("rel_path", "attr"),
    [(r, a) for r, a in OUTPUT_ANCHORS if a is not None],
    ids=[r for r, a in OUTPUT_ANCHORS if a is not None],
)
def test_producer_output_dir_stays_inside_repo_data(rel_path, attr):
    # Arrange
    expected_prefix = str(REPO_ROOT / "data") + os.sep
    # Act
    resolved = _resolve_in_subprocess(rel_path, attr)
    # Assert
    assert resolved.startswith(expected_prefix), (
        f"{rel_path}:{attr} resolved to {resolved!r}, which is outside "
        f"{expected_prefix!r}. Fix the anchor in {rel_path} to use "
        "`project_root(__file__)` from scripts/_shared/_paths.py -- do NOT "
        "'correct' a parent count, and do NOT leave it relative to the cwd."
    )


@pytest.mark.parametrize(("rel_path", "attr"), REPO_ROOT_ANCHORS)
def test_repo_root_anchor_resolves_to_the_repo_root(rel_path, attr):
    # Arrange
    expected = str(REPO_ROOT)
    # Act
    resolved = _resolve_in_subprocess(rel_path, attr)
    # Assert
    assert resolved == expected, (
        f"{rel_path}:{attr} resolved to {resolved!r}, expected {expected!r}. "
        f"Fix the anchor in {rel_path} to use `project_root(__file__)`."
    )


# ---------------------------------------------------------------------------
# 3. Nobody may derive a project path by counting, however they spell it (R1)
# ---------------------------------------------------------------------------


def _python_files_under_scripts() -> list[Path]:
    return [
        p
        for p in sorted(SCRIPTS_DIR.rglob("*.py"))
        if "__pycache__" not in p.parts
        and p.relative_to(REPO_ROOT).as_posix() not in KNOWN_BLOCKED
        and not any(s in p.relative_to(REPO_ROOT).as_posix() for s in SKIP_SUBTREES)
    ]


def _assignment_env(tree: ast.AST) -> dict[str, ast.expr]:
    """First value bound to each simple name, at any nesting level.

    This is the light dataflow that makes the gate spelling-independent:
    ``_HERE = os.path.abspath(__file__)`` followed by
    ``dirname(dirname(_HERE))`` is the same climb as the one-liner, and the
    two-statement form is exactly how the old substring gate was evaded.
    """
    env: dict[str, ast.expr] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name):
                env.setdefault(target.id, node.value)
    return env


def _callee_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _climb(
    node: ast.AST, env: dict[str, ast.expr], stack: frozenset[str]
) -> tuple[int, bool]:
    """How many directory levels ``node`` climbs, and whether it starts at __file__.

    Returns ``(levels, rooted_in_file)``. ``levels`` counts hops UP from the
    file itself, so ``dirname(abspath(__file__))``, ``Path(__file__).parent``
    and ``Path(__file__).parents[0]`` all measure 1 -- the file's own
    directory -- and the historical defect measures 2. Unresolvable
    sub-expressions contribute 0, which biases toward NOT flagging; the
    behavioural gate above is what covers the rest.
    """
    if isinstance(node, ast.Name):
        if node.id == "__file__":
            return 0, True
        if node.id in env and node.id not in stack:
            return _climb(env[node.id], env, stack | {node.id})
        return 0, False
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in _PASSTHROUGH_METHODS:
            return _climb(func.value, env, stack)
        name = _callee_name(node)
        if not node.args:
            return 0, False
        levels, rooted = _climb(node.args[0], env, stack)
        if name == "dirname":
            return levels + 1, rooted
        if name in _PASSTHROUGH_FUNCS:
            return levels, rooted
        return 0, False
    if isinstance(node, ast.Attribute):
        if node.attr == "parent":
            levels, rooted = _climb(node.value, env, stack)
            return levels + 1, rooted
        return 0, False
    if isinstance(node, ast.Subscript):
        value = node.value
        if isinstance(value, ast.Attribute) and value.attr == "parents":
            levels, rooted = _climb(value.value, env, stack)
            index = node.slice
            if isinstance(index, ast.Constant) and isinstance(index.value, int):
                return levels + 1 + index.value, rooted
            # A computed index cannot be shown to be a sibling lookup.
            return levels + 1 + MAX_ALLOWED_CLIMB, rooted
        return 0, False
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        levels, rooted = _climb(node.left, env, stack)
        # Appending DESCENDS. `SCRIPT_DIR / "exp_06_..._out" / "data/x"` climbs
        # one level and then goes two back down, so the composite is not a
        # counted location at all -- it is the script's own sidecar. Treating
        # `/` as a pure passthrough flagged exactly that, a false positive, and
        # a gate with false positives gets deleted.
        segment = _const_str(node.right, env)
        parts = (
            [s for s in segment.replace("\\", "/").split("/") if s and s != "."]
            if segment
            else [""]
        )
        return max(levels - len(parts), 0), rooted
    return 0, False


def _const_str(
    node: ast.AST, env: dict[str, ast.expr], stack: frozenset[str] = frozenset()
) -> str | None:
    """The literal string ``node`` denotes, following simple name bindings."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and node.id in env and node.id not in stack:
        return _const_str(env[node.id], env, stack | {node.id})
    return None


def _first_segment(text: str) -> str:
    return text.replace("\\", "/").split("/")[0]


def _joined_base_and_segment(
    node: ast.AST, env: dict[str, ast.expr]
) -> tuple[ast.AST, str] | None:
    """``(base, first-appended-segment)`` for a join or a ``/`` composition."""
    if (
        isinstance(node, ast.Call)
        and _callee_name(node) == "join"
        and len(node.args) > 1
    ):
        segment = _const_str(node.args[1], env)
        return (node.args[0], segment) if segment else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        segment = _const_str(node.right, env)
        return (node.left, segment) if segment else None
    return None


def _counting_offences(path: Path) -> list[tuple[int, str, str]]:
    """Every place ``path`` derives a project path by COUNTING directory levels.

    Three shapes, all measured in levels rather than matched as text:

    ``root-name``     a counted location assigned to a name that claims to be
                      a project/repository root, at ANY depth;
    ``project-join``  a counted location with a project top-level directory
                      appended to it;
    ``deep-climb``    a climb of more than ``MAX_ALLOWED_CLIMB`` levels, which
                      no sys.path shim in this repository needs.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return []
    env = _assignment_env(tree)
    offences: list[tuple[int, str, str]] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and _ROOT_NAME_RE.match(target.id):
                levels, rooted = _climb(node.value, env, frozenset())
                if levels >= 1 and rooted:
                    offences.append(
                        (
                            node.lineno,
                            "root-name",
                            f"{target.id} = {ast.unparse(node.value)}",
                        )
                    )

        joined = _joined_base_and_segment(node, env)
        if joined is not None:
            base, segment = joined
            if _first_segment(segment) in _PROJECT_TOP_DIRS:
                levels, rooted = _climb(base, env, frozenset())
                if levels >= 1 and rooted:
                    offences.append((node.lineno, "project-join", ast.unparse(node)))

        if isinstance(node, (ast.Call, ast.Attribute, ast.Subscript)):
            levels, rooted = _climb(node, env, frozenset())
            if rooted and levels > MAX_ALLOWED_CLIMB:
                offences.append((node.lineno, "deep-climb", ast.unparse(node)))

    # One report per (line, rule): ast.walk sees every nested sub-expression.
    seen: dict[tuple[int, str], str] = {}
    for lineno, rule, source in offences:
        key = (lineno, rule)
        if key not in seen or len(source) > len(seen[key]):
            seen[key] = source
    return [(ln, rule, src) for (ln, rule), src in sorted(seen.items())]


def _cwd_relative_project_paths(path: Path) -> list[tuple[int, str]]:
    """Every bare relative literal naming a project top-level directory.

    ``Path("data/exp_06_figrecipe_separation")`` has no anchor at all: where it
    lands depends on where the operator was standing. That is the same
    loud-pass class as a parent count -- the output goes somewhere nobody
    reads and the script still exits 0. A literal used as the RIGHT operand of
    ``/`` is fine: something anchors it.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return []
    env = _assignment_env(tree)
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        name = _callee_name(node)
        if (name in {"Path", "PurePath"} and len(node.args) == 1) or name == "join":
            literal = _const_str(node.args[0], env)
        else:
            continue
        if not literal or literal.startswith(("/", "~", ".")):
            continue
        if _first_segment(literal) not in _PROJECT_TOP_DIRS:
            continue
        parent = parents.get(node)
        if (
            isinstance(parent, ast.BinOp)
            and isinstance(parent.op, ast.Div)
            and parent.right is node
        ):
            continue
        hits.append((node.lineno, ast.unparse(node)))
    return hits


@pytest.mark.parametrize("rel_path", sorted(KNOWN_BLOCKED))
def test_known_blocked_exemption_has_not_expired(rel_path):
    """The exemption is only valid while the line-limit hook blocks the file.

    A declared exemption that outlives its reason is how a defect becomes
    permanent. This test states the reason as an assertion: split
    ``register_claims.py`` under the cap and this goes red, which is the
    signal to migrate its anchor and delete it from ``KNOWN_BLOCKED``.
    """
    # Arrange
    path = REPO_ROOT / rel_path
    # Act
    line_count = len(path.read_text(encoding="utf-8").splitlines())
    # Assert
    assert line_count > LINE_CAP, (
        f"{rel_path} is now {line_count} lines, under the {LINE_CAP}-line cap, "
        "so the line-limit hook no longer blocks edits to it. Migrate its "
        "anchor to `project_root(__file__)` and remove it from KNOWN_BLOCKED."
    )


def test_scanned_file_set_is_not_vacuous():
    """R3: the static gates below must be looking at a real tree."""
    # Arrange
    floor = MIN_SCANNED_FILES
    # Act
    found = len(_python_files_under_scripts())
    # Assert
    assert found >= floor, (
        f"only {found} python files found under {SCRIPTS_DIR}, expected at "
        f"least {floor}. The static gates below iterate this list, so a "
        "discovery bug makes them pass without reading anything."
    )


def test_no_script_derives_a_project_path_by_counting_parents():
    """THE GATE. Structural, so it does not care how the count is spelled."""
    # Arrange
    files = _python_files_under_scripts()
    # Act
    offenders = [
        f"{path.relative_to(REPO_ROOT)}:{lineno}: [{rule}] {source}"
        for path in files
        for lineno, rule, source in _counting_offences(path)
    ]
    # Assert
    assert not offenders, (
        "these expressions derive a project path by counting directory levels "
        "from __file__, which is a fact about the file's depth and not about "
        "the project. Replace with `project_root(__file__)` from "
        "scripts/_shared/_paths.py -- do not 'correct' the count:\n  "
        + "\n  ".join(offenders)
    )


def test_no_script_anchors_a_project_path_on_the_cwd():
    """R4's shape: a bare relative ``data/...`` literal anchors on nothing."""
    # Arrange
    files = _python_files_under_scripts()
    # Act
    offenders = [
        f"{path.relative_to(REPO_ROOT)}:{lineno}: {source}"
        for path in files
        for lineno, source in _cwd_relative_project_paths(path)
    ]
    # Assert
    assert not offenders, (
        "these paths name a project directory with no anchor, so where they "
        "land depends on the caller's working directory. Anchor them on "
        "`project_root(__file__)` from scripts/_shared/_paths.py:\n  "
        + "\n  ".join(offenders)
    )


# Every way this repository has spelled, or could spell, "count parents to the
# project root" -- including the two-statement form that was MEASURED to pass
# the previous substring gate with the full suite green.
_DEFECT_SPELLINGS = {
    "chained-dirname-one-liner": (
        "import os\n"
        "PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
    ),
    "parents-index": (
        "from pathlib import Path\n"
        "PROJECT_ROOT = str(Path(__file__).resolve().parents[1])\n"
    ),
    "parent-attribute-chain": (
        "from pathlib import Path\n"
        "PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)\n"
    ),
    "chained-dirname-via-variable": (
        "import os\n"
        "_HERE = os.path.abspath(__file__)\n"
        "PROJECT_ROOT = os.path.dirname(os.path.dirname(_HERE))\n"
    ),
    "dirname-split-across-two-variables": (
        "import os\n"
        "_D = os.path.dirname(os.path.abspath(__file__))\n"
        "PROJECT_ROOT = os.path.dirname(_D)\n"
    ),
    "counted-anchor-under-an-innocent-name": (
        "import os\n"
        "from pathlib import Path\n"
        "_BASE = Path(__file__).resolve().parent.parent\n"
        'OUTPUT_DIR = os.path.join(_BASE, "data", "exp_07_grouper_dedup")\n'
    ),
    "computed-parents-index": (
        "from pathlib import Path\n"
        "_N = 1 + 1\n"
        "PROJECT_ROOT = Path(__file__).resolve().parents[_N]\n"
    ),
}


@pytest.mark.parametrize("spelling", sorted(_DEFECT_SPELLINGS))
def test_the_gate_catches_every_spelling_of_the_defect(spelling, tmp_path):
    """The previous gate caught two of these six. Meaning, not text."""
    # Arrange
    offender = tmp_path / f"{spelling.replace('-', '_')}.py"
    offender.write_text(_DEFECT_SPELLINGS[spelling], encoding="utf-8")
    # Act
    offences = _counting_offences(offender)
    # Assert
    assert offences, (
        f"the gate did not flag the {spelling!r} spelling:\n"
        f"{_DEFECT_SPELLINGS[spelling]}"
    )


def test_the_gate_catches_an_unanchored_project_path(tmp_path):
    """R4's exact shape, as it stood in exp_06 before this commit."""
    # Arrange
    offender = tmp_path / "unanchored.py"
    offender.write_text(
        'from pathlib import Path\nOUTDIR = Path("data/exp_06_figrecipe_separation")\n',
        encoding="utf-8",
    )
    # Act
    offences = _cwd_relative_project_paths(offender)
    # Assert
    assert offences, "the gate did not flag a bare cwd-relative project path"


# The climbs this repository legitimately performs: a sys.path shim reaching
# a sibling package. Flagging these would make the gate unusable, and an
# unusable gate gets deleted.
_LEGITIMATE_ANCHORS = {
    "own-directory": (
        "from pathlib import Path\nSCRIPT_DIR = Path(__file__).resolve().parent\n"
    ),
    "sibling-package-shim": (
        "import sys\n"
        "from pathlib import Path\n"
        "_SCRIPTS_DIR = Path(__file__).resolve().parents[1]\n"
        "sys.path.insert(0, str(_SCRIPTS_DIR))\n"
    ),
    "marker-search-ssot": (
        "from pathlib import Path\n"
        "_SCRIPTS_DIR = next(\n"
        "    p\n"
        "    for p in Path(__file__).resolve().parents\n"
        '    if (p / "_shared/_paths.py").is_file()\n'
        ")\n"
    ),
    "anchored-output-dir": (
        "import os\n"
        "from _shared._paths import project_root\n"
        "PROJECT_ROOT = str(project_root(__file__))\n"
        'OUTPUT_DIR = os.path.join(PROJECT_ROOT, "data", "exp_07_grouper_dedup")\n'
    ),
    # exp_06's figrecipe sidecar: one level up, then back DOWN into the
    # script's own gitignored `<script>_out/` mirror. Net descent, not a
    # counted project path -- and the first cut of this gate flagged it.
    "figrecipe-sidecar-mirror": (
        "from pathlib import Path\n"
        'FIGRECIPE_SAVE_REL = "data/exp_06_figrecipe_separation"\n'
        "SCRIPT_DIR = Path(__file__).resolve().parent\n"
        "FIGRECIPE_OUTDIR = (\n"
        '    SCRIPT_DIR / "exp_06_figrecipe_separation_out" / FIGRECIPE_SAVE_REL\n'
        ")\n"
    ),
}


@pytest.mark.parametrize("case", sorted(_LEGITIMATE_ANCHORS))
def test_the_gate_leaves_legitimate_anchors_alone(case, tmp_path):
    # Arrange
    sample = tmp_path / f"{case.replace('-', '_')}.py"
    sample.write_text(_LEGITIMATE_ANCHORS[case], encoding="utf-8")
    # Act
    offences = _counting_offences(sample) + [
        (ln, "cwd", src) for ln, src in _cwd_relative_project_paths(sample)
    ]
    # Assert
    assert not offences, (
        f"the gate flagged the legitimate {case!r} anchor: {offences}. A gate "
        "with false positives gets deleted, taking the true positives with it."
    )


# EOF
