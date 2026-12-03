"""No secret-looking value may reach test output or logs.

Regression for 2026-11-18: a failing test's traceback printed the arguments
of ``subprocess.Popen`` — the whole environment, a bot token included — into
a log. tests/conftest.py now scrubs secret-shaped variables; these tests pin
the recogniser and prove the end-to-end property with a canary.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts._shared._redact import REDACTED, drop_dangling_git_config, is_secret, redact_env
from scripts._shared._subenv import child_env

CANARY = "canary-9f3c1e7d2b8a4f60"


@pytest.mark.parametrize(
    "name, value",
    [
        ("OPENAI_API_KEY", "sk-abcdefghijklmnop"),
        ("CCT_BOT_TOKEN_TODO", "1234567890:ABCdefGhIJKlmNoPQRstuVWxyz"),
        ("GH_TOKEN", "ghp_abcdefghijklmnopqrstu"),
        ("DB_PASSWORD", "hunter2hunter2"),
        ("SAC_LISTEN_BEARER", "abcdef0123456789"),
        ("AWS_SECRET_ACCESS_KEY", "abc/def+ghi"),
        ("STORE_URL", "postgresql://user:pw@db.example:5432/x"),
        ("SCITEX_STORE_DSN", "host=/run/pg dbname=x password=pw"),
    ],
)
def test_secret_shaped_entry_is_recognised(name, value):
    # Arrange
    entry = (name, value)
    # Act
    got = is_secret(*entry)
    # Assert
    assert got is True


@pytest.mark.parametrize(
    "name, value",
    [
        ("CLAUDE_CODE_MAX_OUTPUT_TOKENS", "8192"),  # configuration number
        ("PATH", "/usr/bin:/bin"),
        ("SCITEX_STORE_DSN", "postgresql:///db?host=/run/user/1000/stxpg&port=55999"),
        ("HOME", "/home/u"),
    ],
)
def test_ordinary_entry_is_not_a_secret(name, value):
    # Arrange
    entry = (name, value)
    # Act
    got = is_secret(*entry)
    # Assert
    assert got is False


def test_redact_env_replaces_only_secret_values():
    # Arrange
    env = {"HOME": "/home/u", "MY_API_KEY": CANARY}
    # Act
    got = redact_env(env)
    # Assert
    assert got == {"HOME": "/home/u", "MY_API_KEY": REDACTED}


def test_suite_process_holds_no_secret_shaped_env():
    # Arrange
    env = dict(os.environ)
    # Act
    leaked = [k for k, v in env.items() if is_secret(k, v)]
    # Assert
    assert leaked == []


def test_dangling_git_config_group_is_dropped():
    # Arrange: a harness `git -c` group whose KEYs the secret scrub removed
    # (COUNT survives as a plain number) -- every git call exits 128 with
    # "missing config key GIT_CONFIG_KEY_0".
    env = {"GIT_CONFIG_COUNT": "2", "GIT_CONFIG_VALUE_0": "x", "GIT_CONFIG_VALUE_1": "y"}
    # Act
    drop_dangling_git_config(env)
    # Assert
    assert env == {}


def test_dangling_git_config_group_reports_what_it_dropped():
    # Arrange
    env = {"GIT_CONFIG_COUNT": "2", "GIT_CONFIG_VALUE_0": "x", "GIT_CONFIG_VALUE_1": "y"}
    # Act
    dropped = drop_dangling_git_config(env)
    # Assert
    assert sorted(dropped) == ["GIT_CONFIG_COUNT", "GIT_CONFIG_VALUE_0", "GIT_CONFIG_VALUE_1"]


def test_complete_git_config_group_is_kept():
    # Arrange
    env = {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "user.name",
        "GIT_CONFIG_VALUE_0": "suite",
    }
    # Act
    drop_dangling_git_config(env)
    # Assert
    assert env["GIT_CONFIG_COUNT"] == "1"


def test_complete_git_config_group_reports_nothing():
    # Arrange
    env = {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "user.name",
        "GIT_CONFIG_VALUE_0": "suite",
    }
    # Act
    dropped = drop_dangling_git_config(env)
    # Assert
    assert dropped == []


def test_failing_subprocess_traceback_never_prints_a_secret(tmp_path):
    # Arrange: an inner pytest run, with a canary secret in its environment
    # and the suite's conftest loaded as a plugin, fails inside
    # subprocess.run(env=os.environ) -- exactly the 2026-11-18 leak path
    (tmp_path / "test_leaky.py").write_text(
        textwrap.dedent(
            """
            import os, subprocess
            def test_fails_inside_popen():
                subprocess.run(["/nonexistent/interpreter"], env=os.environ)
            """
        )
    )
    env = child_env(extra={"LEAK_CANARY_API_KEY": CANARY, "PYTHONPATH": str(REPO_ROOT)})
    # Act
    res = subprocess.run(
        [sys.executable, "-m", "pytest", str(tmp_path / "test_leaky.py"),
         "-p", "tests.conftest", "-p", "no:cacheprovider", "--tb=long", "-q"],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    # Assert: the inner test did fail with a long traceback, and no canary
    assert res.returncode == 1 and "FileNotFoundError" in res.stdout and CANARY not in res.stdout + res.stderr  # fmt: skip
