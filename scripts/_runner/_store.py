"""Per-run Clew store: one database per run on the PRIVATE Postgres."""

from __future__ import annotations

import re
import subprocess

from scripts._shared._subenv import child_env

from ._layout import (
    C_PG_SOCKET_DIR,
    FORBIDDEN_PG_PORTS,
    PG_PORT,
    PG_SOCKET_DIR,
    PG_USER,
)

_DB_NAME = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
#: Bound for CREATE/DROP DATABASE. Both can wait for a checkpoint, which on
#: the shared private server under other workers' IO load took longer than
#: the earlier 60 s (2026-11-19: ``DROP DATABASE`` waiting in
#: ``CheckpointStart``; the E3 run died on a 60 s ``dropdb`` timeout).
DB_DDL_TIMEOUT_S = 900


def _pg_args() -> list[str]:
    if PG_PORT in FORBIDDEN_PG_PORTS:
        raise RuntimeError(f"refusing port {PG_PORT}: that is the fleet store")
    return ["-h", PG_SOCKET_DIR, "-p", str(PG_PORT), "-U", PG_USER]


def _check_name(db: str) -> str:
    if not _DB_NAME.match(db):
        raise ValueError(f"bad database name: {db!r}")
    return db


def create_role(role: str) -> str:
    """A per-run login role that can own its database and nothing more.

    NOSUPERUSER matters: a superuser can run ``COPY ... PROGRAM`` on the host
    (see _egress.PgPin). The role is kept after the run with its database.
    """
    sql = (
        f"CREATE ROLE {_check_name(role)} LOGIN NOSUPERUSER NOCREATEDB "
        "NOCREATEROLE NOREPLICATION NOBYPASSRLS"
    )
    subprocess.run(
        ["psql", *_pg_args(), "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-qc", sql],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
        env=child_env(),
    )
    return role


def create_db(db: str, template: str | None = None, owner: str | None = None) -> str:
    cmd = ["createdb", *_pg_args()]
    if template:
        cmd += ["-T", _check_name(template)]
    if owner:
        cmd += ["-O", _check_name(owner)]
    subprocess.run(
        [*cmd, _check_name(db)],
        check=True,
        capture_output=True,
        text=True,
        timeout=DB_DDL_TIMEOUT_S,
        env=child_env(),
    )
    return db


def drop_db(db: str) -> None:
    subprocess.run(
        ["dropdb", "--if-exists", *_pg_args(), _check_name(db)],
        check=True,
        capture_output=True,
        text=True,
        timeout=DB_DDL_TIMEOUT_S,
        env=child_env(),
    )


def container_dsn(db: str, user: str = PG_USER) -> str:
    """DSN as seen INSIDE the container (socket dir bound at C_PG_SOCKET_DIR)."""
    return (
        f"postgresql:///{_check_name(db)}?host={C_PG_SOCKET_DIR}&port={PG_PORT}"
        f"&user={_check_name(user)}"
    )


def socket_name() -> str:
    """libpq's socket file name inside a socket directory."""
    return f".s.PGSQL.{PG_PORT}"


def host_dsn(db: str) -> str:
    """The same database as seen from the host (for scripts._capture_recall)."""
    return f"postgresql:///{_check_name(db)}?host={PG_SOCKET_DIR}&port={PG_PORT}&user={PG_USER}"
