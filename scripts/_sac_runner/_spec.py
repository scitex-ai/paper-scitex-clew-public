"""Render one run's SAC spec + to_home from the shared base and the arm.

Arms are the SAME data as the hand-made runner (scripts/_runner/arms.yaml);
an arm contributes ONLY its declared factors:

* AGENTS.md            -> committed into the project repo (the agent's cwd)
* skills               -> copied from the IMAGE's agent venv into
                          to_home/.hermes/skills/<name> (the exact copies the
                          agent's own python ships, as in scripts/_runner)
* hermes.files         -> to_home/.hermes/<target>
* hermes.config.hooks  -> to_home/.hermes/config.yaml (SAC keeps ONLY the
                          ``hooks`` key of an authored profile config:
                          runtimes/_hermes_hook_config.py)

Every other ``hermes.config`` key cannot be delivered through SAC v0.39.3
(it regenerates config.yaml) and is reported in ``undelivered`` so a result
can never silently claim a factor it did not apply.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from scripts._runner._arms import Arm
from scripts._runner._files import dump_yaml, read_yaml
from scripts._shared._subenv import APPTAINER_NAMES, child_env

PKG_DIR = Path(__file__).resolve().parent
BASE_SPEC = PKG_DIR / "specs" / "solver.base.yaml"
FINISH_PROTOCOL = PKG_DIR / "solver_text" / "finish_protocol.txt"
#: SAC (v0.39.3) refuses to start a Hermes agent without a verified
#: home-level AGENTS.md, which it passes to Hermes as agent.system_prompt.
#: Every arm gets THIS neutral file; an arm's own AGENTS.md is project
#: context in the agent's cwd, exactly as in scripts/_runner.
HOME_AGENTS_MD = PKG_DIR / "solver_text" / "home_AGENTS.md"

#: hermes.config keys SAC turns into something equivalent (see solver.base.yaml).
DELIVERED_ELSEWHERE = {
    "hooks_auto_accept": "env HERMES_ACCEPT_HOOKS=1 (base spec, every arm)",
}
PLACEHOLDERS = (
    "REPO",
    "WORKDIR",
    "PG_DIR",
    "MODEL_KEY",
    "SANDBOX_ROOT",
    "SAC_PREFIX",
    "SAC_PYTHON_ROOT",
    "STORE_DSN",
    "IMAGE",
    "PROMPT",
    "BUDGET_S",
)


def prompt_text(task_file: Path) -> str:
    """Task text + the shared finish protocol: identical for every arm."""
    return task_file.read_text().rstrip() + "\n\n" + FINISH_PROTOCOL.read_text().strip()


def _yaml_scalar(value: str) -> str:
    """A single-quoted YAML scalar (the template quotes every placeholder)."""
    return value.replace("'", "''")


def render_spec(values: dict[str, str], base: Path = BASE_SPEC) -> str:
    """The base spec with every ``{{ KEY }}`` filled; fails on any leftover."""
    missing = [k for k in PLACEHOLDERS if k not in values]
    if missing:
        raise KeyError(f"missing placeholder values: {missing}")
    text = base.read_text()
    for key in PLACEHOLDERS:
        val = str(values[key])
        if key == "PROMPT":
            # JSON string = YAML double-quoted scalar: newlines survive exactly
            val = json.dumps(val)  # stx-allow: STX-IO006 (a scalar, not a file)
        elif key != "BUDGET_S":
            val = _yaml_scalar(val)  # the template single-quotes it
        text = text.replace("{{ " + key + " }}", val)
    if "{{" in text:
        raise ValueError("unfilled placeholder in the rendered spec")
    return text


def write_spec(path: Path, text: str) -> dict:
    """Write the rendered spec and parse it back (must stay valid YAML)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return read_yaml(path)


def fill_patch(patch, values: dict[str, str]):
    """``patch`` with every ``{{ KEY }}`` in a string leaf replaced by
    ``values[KEY]`` (a per-run path such as the agent's WORKDIR); fails on a
    placeholder it cannot fill. Keys (dotted paths) are never rewritten."""
    if isinstance(patch, dict):
        return {k: fill_patch(v, values) for k, v in patch.items()}
    if isinstance(patch, list):
        return [fill_patch(v, values) for v in patch]
    if not isinstance(patch, str):
        return patch
    for key, val in values.items():
        patch = patch.replace("{{ " + key + " }}", str(val))
    if "{{" in patch:
        raise ValueError(f"unfilled placeholder in a spec patch value: {patch!r}")
    return patch


def patch_spec(doc: dict, patch: dict[str, object]) -> dict:
    """Set each ``dotted.path -> value`` of a DECLARED patch on a parsed spec.

    Every key must already exist: a patch may change a field of the shared
    base spec, never add one, so a role (e.g. the E4 reader) cannot differ
    from the solver by anything undeclared. The one exception is EXPLICIT:
    ``dotted.path+`` names an existing MAPPING and adds the given keys to it
    (e.g. one container env variable), or an existing LIST and appends the
    given entries (e.g. read-only binds); a key or entry the base already has
    is refused, never overwritten or repeated.
    """
    for dotted, value in patch.items():
        node = doc
        merge = dotted.endswith("+")
        *path, last = dotted.rstrip("+").split(".")
        for k in path:
            node = node[k]
        if last not in node:
            raise KeyError(f"spec patch names a field the base spec lacks: {dotted}")
        if not merge:
            node[last] = value
            continue
        if isinstance(node[last], list) and isinstance(value, list):
            clash = [v for v in value if v in node[last]]
            if clash or len(value) != len({repr(v) for v in value}):
                raise KeyError(f"spec patch {dotted} would repeat entries: {clash or value}")  # fmt: skip
            node[last] = [*node[last], *value]
            continue
        if not isinstance(node[last], dict) or not isinstance(value, dict):
            raise TypeError(f"spec patch {dotted}: both sides must be mappings or lists")  # fmt: skip
        clash = sorted(set(node[last]) & set(value))
        if clash:
            raise KeyError(f"spec patch {dotted} would overwrite base keys: {clash}")
        node[last] = {**node[last], **value}
    return doc


def stage_skills(arm: Arm, image: Path, dest: Path) -> list[str]:
    """Copy the arm's skills OUT OF THE IMAGE's agent venv into ``dest``."""
    if not arm.skills:
        return []
    dest.mkdir(parents=True, exist_ok=True)
    specs = " ".join(f"{n}={arm.skill_paths[n]}" for n in arm.skills)
    script = (
        "site=$(python -c \"import sysconfig; print(sysconfig.get_paths()['purelib'])\"); "
        "for spec in " + specs + "; do n=${spec%%=*}; rel=${spec#*=}; "
        'test -f "$site/$rel/SKILL.md" || { echo "skill not installed: $n" >&2; exit 3; }; '
        'cp -rf "$site/$rel" "/dst/$n"; done'
    )
    subprocess.run(
        [
            "apptainer",
            "exec",
            "--containall",
            "--cleanenv",
            "--bind",
            f"{dest}:/dst",
            str(image),
            "bash",
            "-lc",
            script,
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=300,
        env=child_env(*APPTAINER_NAMES),
    )
    return sorted(p.name for p in dest.iterdir())


def stage_to_home(arm: Arm, image: Path, to_home: Path) -> dict:
    """Build the arm's to_home tree; return what was staged and what was not."""
    hermes = to_home / ".hermes"
    hermes.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(HOME_AGENTS_MD, to_home / "AGENTS.md")
    staged_skills = stage_skills(arm, image, hermes / "skills")
    files = []
    for target, src in sorted((arm.hermes.get("files") or {}).items()):
        dst = hermes / target
        dst.parent.mkdir(parents=True, exist_ok=True)
        if Path(src).is_dir():
            shutil.copytree(
                src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
            )
        else:
            shutil.copyfile(src, dst)
        files.append(target)
    config = dict(arm.hermes.get("config") or {})
    hooks = config.pop("hooks", None)
    if hooks:
        (hermes / "config.yaml").write_text(dump_yaml({"hooks": hooks}))
    delivered_elsewhere = {
        k: DELIVERED_ELSEWHERE[k] for k in config if k in DELIVERED_ELSEWHERE
    }
    undelivered = {k: v for k, v in config.items() if k not in DELIVERED_ELSEWHERE}
    return {
        "skills": staged_skills,
        "hermes_files": files,
        "hermes_hooks": sorted(hooks) if hooks else [],
        "delivered_elsewhere": delivered_elsewhere,
        "undelivered": undelivered,
    }
