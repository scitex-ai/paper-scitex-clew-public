"""The compile path must never reach the fleet store.

scitex-writer >= 2.44 renders claims through scitex-clew, which opens the store
``SCITEX_STORE_DSN`` names, or the fleet store (``fleet-store-host:55432``) when
it is unset, and copies ``claims.json`` into it. ``scripts._store`` refuses
every DSN that is not demonstrably private, and ``make compile`` runs that check
before the engine. Nothing here connects to a database.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from scripts._store import UnsafeStoreError, check_private_dsn, socket_dsn

from scripts._shared._subenv import child_env

REPO = Path(__file__).resolve().parents[2]
PRIVATE = socket_dsn(
    "/run/user/1000/stxpg", 55999, "ywatanabe__cli", "paper_scitex_clew"
)

REFUSED = {
    "unset": None,
    "empty": "",
    "blank": "   ",
    "sqlite_path": "/home/u/.scitex/clew/db.sqlite",
    "mysql": "mysql://u@h:3306/db",
    "primary_netloc": "postgresql://u@fleet-store-host:5433/scitex",
    "primary_host_param": "postgresql://u@/scitex?host=fleet-store-host&port=6000",
    "primary_fqdn": "postgresql://u@FLEET-STORE-HOST.lan:6000/scitex",
    "fleet_port_netloc": "postgresql://u@localhost:55432/scitex",
    "fleet_port_param": "postgresql://u@/scitex?host=/run/x&port=55432",
    "fleet_port_in_list": "postgresql://u@/scitex?host=/a,/b&port=55999,55432",
    "no_host": "postgresql:///scitex?port=55999",
    "no_port": "postgresql://u@/scitex?host=/run/user/1000/stxpg",
    "no_port_tcp": "postgresql://u@localhost/scitex",
}


def _refusal(dsn):
    """The guard's refusal message, or None when it accepts ``dsn``."""
    try:
        check_private_dsn(dsn)
    except UnsafeStoreError as exc:
        return str(exc)
    return None


@pytest.mark.parametrize("dsn", REFUSED.values(), ids=REFUSED.keys())
def test_guard_refuses_a_dsn_that_is_not_demonstrably_private(dsn):
    # Arrange
    candidate = dsn
    # Act
    refusal = _refusal(candidate)
    # Assert
    assert refusal is not None


def test_guard_accepts_the_private_socket_store():
    # Arrange
    dsn = PRIVATE
    # Act
    where = check_private_dsn(dsn)
    # Assert
    assert where == "host=/run/user/1000/stxpg port=55999 db=paper_scitex_clew"


def test_guard_never_echoes_a_password():
    # Arrange
    dsn = "postgresql://u:s3cret-pw@fleet-store-host:55432/scitex"
    # Act
    refusal = _refusal(dsn)
    # Assert
    assert refusal is not None and "s3cret-pw" not in refusal


def _cli(dsn):
    extra = {"PYTHONPATH": str(REPO)}
    if dsn is not None:
        extra["SCITEX_STORE_DSN"] = dsn
    return subprocess.run(
        [sys.executable, "-m", "scripts._store", "check"],
        check=False,
        cwd=REPO,
        env=child_env(extra=extra),
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.parametrize(
    "dsn", [None, REFUSED["primary_netloc"], REFUSED["fleet_port_param"]]
)
def test_check_cli_exits_2_on_an_unsafe_dsn(dsn):
    # Arrange
    expected = 2
    # Act
    proc = _cli(dsn)
    # Assert
    assert (proc.returncode, "REFUSED" in proc.stderr) == (expected, True)


def test_check_cli_exits_0_on_the_private_store():
    # Arrange
    expected = 0
    # Act
    proc = _cli(PRIVATE)
    # Assert
    assert proc.returncode == expected, proc.stderr


def _make_compile(*args, dsn=None):
    extra = {"PAPER_PYTHON": sys.executable}
    if dsn is not None:
        extra["SCITEX_STORE_DSN"] = dsn
    return subprocess.run(
        ["make", "--no-print-directory", "-C", str(REPO), "compile", *args],
        check=False,
        env=child_env(extra=extra),
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.parametrize(
    "dsn",
    ["", REFUSED["primary_netloc"], REFUSED["fleet_port_netloc"]],
    ids=["empty", "scitex_primary", "port_55432"],
)
def test_make_compile_refuses_before_the_engine_runs(dsn):
    # Arrange
    engine_marker = "compile.sh"
    # Act
    proc = _make_compile(dsn=dsn)
    # Assert
    assert (
        proc.returncode != 0
        and "REFUSED" in proc.stderr
        and engine_marker not in proc.stdout
    ), (proc.returncode, proc.stdout[-2000:], proc.stderr[-2000:])


def test_make_compile_defaults_to_the_private_store_and_checks_it_first():
    # Arrange
    lines_needed = ("scripts._store check", "compile.sh -m")
    # Act
    dry = _make_compile("-n").stdout.splitlines()
    # Assert
    order = [next(i for i, ln in enumerate(dry) if n in ln) for n in lines_needed]
    assert order == sorted(order) and all(
        "paper_scitex_clew" in dry[i] and "port=55999" in dry[i] for i in order
    ), dry


def test_provisioning_never_uses_scitex_devs_cluster_wide_managed_role_names():
    """scitex_dev detects ``scitex_store_owner``/``scitex_rw`` in ``pg_roles``.

    Creating them on the shared private cluster made EVERY database on it a
    managed store, so the harnesses' fresh per-run databases refused Store()
    DDL (StoreProvisionError) and the E2/E3/E5 integration tests failed.
    """
    # Arrange
    from scripts._store._guard import CLUSTER_MANAGED_ROLES, OWNER_ROLE, WRITER_ROLE

    # Act
    clash = {OWNER_ROLE, WRITER_ROLE} & set(CLUSTER_MANAGED_ROLES)
    # Assert
    assert not clash
