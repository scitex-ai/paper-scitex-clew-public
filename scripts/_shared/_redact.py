"""Keep secrets out of logs: recognise secret-shaped environment entries.

A variable is secret-shaped when its NAME says so (``*KEY*``, ``*TOKEN*``,
``*SECRET*``, ``*PASSWORD*``/``*PASSWD*``, ``*BEARER*``, ``*CREDENTIAL*``,
``*AUTH*``) and its value is not a plain small number (``*_MAX_OUTPUT_TOKENS
=8192`` is configuration, not a secret), or when its VALUE is a DSN/URL
carrying credentials (``scheme://user:pass@host``, ``password=...``).

Used by ``tests/conftest.py`` to scrub the test process environment, so a
failing test's traceback (pytest prints the arguments of every frame,
including ``subprocess.Popen(env=...)``) can never print a secret.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, MutableMapping

REDACTED = "<redacted>"

_SECRET_NAME = re.compile(
    r"KEY|TOKEN|SECRET|PASSW(?:OR)?D|BEARER|CREDENTIAL|AUTH", re.IGNORECASE
)
_PLAIN_NUMBER = re.compile(r"\d{1,9}")
_CRED_URL = re.compile(r"://[^/\s@:]*:[^/\s@]+@")
_CRED_PARAM = re.compile(r"(?:^|[?&\s;])(?:password|passwd|pwd)=[^&\s;]+", re.IGNORECASE)


def is_secret(name: str, value: str) -> bool:
    """True when ``name=value`` must never reach a log."""
    if _CRED_URL.search(value) or _CRED_PARAM.search(value):
        return True
    if not _SECRET_NAME.search(name):
        return False
    return bool(value) and not _PLAIN_NUMBER.fullmatch(value.strip())


def secret_names(env: Mapping[str, str]) -> list[str]:
    """Names (never values) of the secret-shaped entries of ``env``."""
    return sorted(k for k, v in env.items() if is_secret(k, v))


def redact_env(env: Mapping[str, str]) -> dict[str, str]:
    """A copy of ``env`` with every secret-shaped value replaced."""
    return {k: (REDACTED if is_secret(k, v) else v) for k, v in env.items()}


def scrub_env(env: MutableMapping[str, str]) -> list[str]:
    """Remove secret-shaped entries from ``env`` in place; return their names."""
    names = secret_names(env)
    for k in names:
        del env[k]
    return names


def drop_dangling_git_config(env: MutableMapping[str, str]) -> list[str]:
    """Drop an incomplete harness ``git -c`` group from ``env`` in place.

    A launcher passes ``git -c`` options as ``GIT_CONFIG_COUNT`` plus
    ``GIT_CONFIG_KEY_<i>`` / ``GIT_CONFIG_VALUE_<i>``. The names
    ``GIT_CONFIG_KEY_<i>`` match the secret recogniser above (``*KEY*``)
    while ``GIT_CONFIG_COUNT`` (a plain number) survives the scrub, so a
    scrubbed process keeps a ``COUNT`` with no keys and every ``git``
    invocation dies with ``missing config key GIT_CONFIG_KEY_0``
    (exit 128). A complete group is left alone; an incomplete one can
    never work, so the whole group goes. Returns the removed names.
    """
    try:
        count = int(str(env.get("GIT_CONFIG_COUNT", "")).strip())
    except ValueError:
        count = 0
    if count <= 0:
        return []
    if all(f"GIT_CONFIG_KEY_{i}" in env and f"GIT_CONFIG_VALUE_{i}" in env for i in range(count)):
        return []
    dropped = [k for k in list(env) if k == "GIT_CONFIG_COUNT" or k.startswith("GIT_CONFIG_KEY_") or k.startswith("GIT_CONFIG_VALUE_")]
    for k in dropped:
        del env[k]
    return sorted(dropped)
