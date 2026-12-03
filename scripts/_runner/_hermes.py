"""Per-run Hermes profile: config.yaml (Muse via OpenCode Go) + seeded skeleton."""

from __future__ import annotations

import shutil
from pathlib import Path

from ._files import dump_yaml
from ._layout import SEED_ROOT

MODEL = "muse-spark-1.3-contributor"
BASE_URL = "https://opencode.ai/zen/go/v1"
PROVIDER_ID = "go-muse"

#: Profile subtrees that are pure install/cache state (safe to reuse across
#: runs). Everything else — sessions, state.db, memories, logs, skills, SOUL —
#: is per-run and is NEVER seeded, so no run can see another run's history.
SEED_DIRS = ("tools", "installs", "cache")


def render_config(
    key_var: str,
    session_header: str,
    max_turns: int,
    model: str = MODEL,
    base_url: str = BASE_URL,
    reasoning_effort: str = "medium",
    extra: dict | None = None,
) -> str:
    """config.yaml text. ``key_var`` is an env var NAME; the value is never written.

    ``extra`` (an arm's ``hermes.config``) is deep-merged over the base.
    """
    headers = {"x-opencode-session": session_header}
    doc = {
        "model": {
            "default": model,
            "provider": f"custom:{PROVIDER_ID}",
            "api_mode": "responses",
            "extra_headers": dict(headers),
        },
        "providers": {
            PROVIDER_ID: {
                "name": PROVIDER_ID,
                "base_url": base_url,
                "key_env": key_var,
                "transport": "responses",
                "model": model,
                "default_model": model,
                "models": {model: {}},
                "extra_headers": {"User-Agent": "stx-oneshot", **headers},
            }
        },
        "fallback_providers": [],
        "toolsets": ["hermes-cli"],
        "agent": {
            "max_turns": int(max_turns),
            "reasoning_effort": reasoning_effort,
            "disabled_toolsets": ["delegation"],
        },
        "auxiliary": {
            "title_generation": {"enabled": False},
            "background_review": {"enabled": False},
        },
    }
    return dump_yaml(deep_merge(doc, extra or {}))


def deep_merge(base: dict, over: dict) -> dict:
    """``over`` merged into a copy of ``base``; nested dicts merge, the rest replaces."""
    out = dict(base)
    for k, v in over.items():
        out[k] = (
            deep_merge(out[k], v)
            if isinstance(v, dict) and isinstance(out.get(k), dict)
            else v
        )
    return out


def stage_files(hermes_home: Path, files: dict[str, Path]) -> list[str]:
    """Copy an arm's profile files (target relative to HERMES_HOME <- source)."""
    staged = []
    for target, src in sorted(files.items()):
        dst = hermes_home / target
        dst.parent.mkdir(parents=True, exist_ok=True)
        if Path(src).is_dir():
            shutil.copytree(
                src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
            )
        else:
            shutil.copyfile(src, dst)
        staged.append(target)
    return staged


def seed_dir(image: str | Path) -> Path:
    return SEED_ROOT / Path(image).name


def seed_profile(hermes_home: Path, image: str | Path) -> bool:
    """Copy the image's seed (install/cache state only) into a fresh profile."""
    src = seed_dir(image)
    if not src.is_dir():
        return False
    for name in SEED_DIRS:
        if (src / name).is_dir():
            shutil.copytree(
                src / name, hermes_home / name, symlinks=True, dirs_exist_ok=True
            )
    return True


def save_seed(hermes_home: Path, image: str | Path) -> bool:
    """After a successful run, keep its install/cache state as the image's seed.

    Valid only because the profile is always mounted at the SAME in-container
    path (absolute paths inside it stay correct).
    """
    dst = seed_dir(image)
    if dst.is_dir():
        return False
    tmp = dst.with_name(dst.name + ".partial")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for name in SEED_DIRS:
        if (hermes_home / name).is_dir():
            shutil.copytree(hermes_home / name, tmp / name, symlinks=True)
    tmp.rename(dst)
    return True
