"""Provision this paper's PRIVATE clew/writer store (idempotent).

Run as the private cluster's superuser (``python -m scripts._store provision``).
It touches only:

* the paper-scoped roles ``paper_scitex_clew_owner`` / ``paper_scitex_clew_rw``
  (NOLOGIN) and the app login ``ywatanabe__cli`` (member of the rw role),
  created if absent;
* the database ``paper_scitex_clew`` (owned by the owner role), created if
  absent, with the store contract's protective timeouts.

It never creates scitex_dev's default ``scitex_store_owner`` / ``scitex_rw``:
scitex_dev detects those two names cluster-wide, so their existence turns
EVERY database on the shared private cluster into a managed store whose fresh
tables can no longer be created by Store() (it broke the E2/E3/E5 harnesses'
per-run databases). The paper-scoped pair gives the same owner/DML split to
``provision_store_acl`` without that cluster-wide side effect. Also provisioned:
* the clew and writer Store tables inside that database, created or
  re-owned by ``scitex_dev.store.provision_store_acl`` and verified by
  ``inspect_store_acl`` as the app login.

Nothing else on the cluster is changed. The fleet store is refused by
``check_private_dsn`` before any connection is made.
"""

from __future__ import annotations

from ._guard import (
    APP_ROLE,
    CLUSTER_MANAGED_ROLES,
    DATABASE,
    OWNER_ROLE,
    WRITER_ROLE,
    check_private_dsn,
    socket_dsn,
)

#: Store contract §1.1: a blocked writer fails instead of waiting forever.
TIMEOUTS = {
    "idle_in_transaction_session_timeout": "300s",
    "lock_timeout": "90s",
}


def _schemas():
    """Every Store schema the compile path (writer -> clew) can open."""
    from scitex_clew._attest._stamp import STAMPS_SCHEMA
    from scitex_clew._citation._model import CITATIONS_SCHEMA
    from scitex_clew._claim._store import _CLAIMS_SCHEMA
    from scitex_clew._db._schema import (
        ENVIRONMENTS_SCHEMA,
        FILE_HASHES_SCHEMA,
        RUNS_SCHEMA,
        SESSION_PARENTS_SCHEMA,
        VERIFICATION_RESULTS_SCHEMA,
    )
    from scitex_writer._annotations._store import annotation_schema

    clew = (
        RUNS_SCHEMA,
        FILE_HASHES_SCHEMA,
        VERIFICATION_RESULTS_SCHEMA,
        SESSION_PARENTS_SCHEMA,
        ENVIRONMENTS_SCHEMA,
        _CLAIMS_SCHEMA,
        CITATIONS_SCHEMA,
        STAMPS_SCHEMA,
    )
    out = [("scitex_clew", schema) for schema in clew]
    out.append(("scitex_writer", annotation_schema()))
    return out


def _ensure_role(conn, role: str, *, login: bool, member_of: str | None = None):
    from psycopg import sql

    if conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
        if (
            member_of
            and not conn.execute(
                "SELECT pg_has_role(%s, %s, 'MEMBER')", (role, member_of)
            ).fetchone()[0]
        ):
            conn.execute(
                sql.SQL("GRANT {} TO {}").format(
                    sql.Identifier(member_of), sql.Identifier(role)
                )
            )
            print(f"granted {member_of} to {role}")
        return
    stmt = sql.SQL("CREATE ROLE {} " + ("LOGIN" if login else "NOLOGIN")).format(
        sql.Identifier(role)
    )
    if member_of:
        stmt = stmt + sql.SQL(" IN ROLE {}").format(sql.Identifier(member_of))
    conn.execute(stmt)
    print(f"created role {role}")


def _cluster_objects(socket: str, port: int, admin: str) -> None:
    import psycopg
    from psycopg import sql

    with psycopg.connect(
        socket_dsn(socket, port, admin, "postgres"), autocommit=True
    ) as conn:
        _ensure_role(conn, OWNER_ROLE, login=False)
        _ensure_role(conn, WRITER_ROLE, login=False)
        _ensure_role(conn, APP_ROLE, login=True, member_of=WRITER_ROLE)
        if not conn.execute(
            "SELECT 1 FROM pg_database WHERE datname=%s", (DATABASE,)
        ).fetchone():
            conn.execute(
                sql.SQL("CREATE DATABASE {} OWNER {}").format(
                    sql.Identifier(DATABASE), sql.Identifier(OWNER_ROLE)
                )
            )
            print(f"created database {DATABASE}")
        conn.execute(
            sql.SQL("ALTER DATABASE {} OWNER TO {}").format(
                sql.Identifier(DATABASE), sql.Identifier(OWNER_ROLE)
            )
        )
        for key, value in TIMEOUTS.items():
            conn.execute(
                sql.SQL("ALTER DATABASE {} SET {} = {}").format(
                    sql.Identifier(DATABASE), sql.Identifier(key), sql.Literal(value)
                )
            )
    with psycopg.connect(
        socket_dsn(socket, port, admin, DATABASE), autocommit=True
    ) as conn:
        conn.execute(
            sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(
                sql.Identifier(WRITER_ROLE)
            )
        )


def provision(socket: str, port: int, admin: str) -> bool:
    """Provision roles, database and every Store; True when all are ready."""
    from scitex_dev.store import StoreTarget, inspect_store_acl, provision_store_acl

    admin_dsn = socket_dsn(socket, port, admin, DATABASE)
    app_dsn = socket_dsn(socket, port, APP_ROLE, DATABASE)
    check_private_dsn(admin_dsn)
    check_private_dsn(app_dsn)
    if {OWNER_ROLE, WRITER_ROLE} & set(CLUSTER_MANAGED_ROLES):
        raise ValueError("refusing to create scitex_dev's cluster-wide managed roles")
    acl = {"owner_role": OWNER_ROLE, "writer_role": WRITER_ROLE}

    _cluster_objects(socket, port, admin)
    ok = True
    for pkg, schema in _schemas():
        provision_store_acl(
            StoreTarget.postgres(admin_dsn, pkg=pkg, name=schema.name), schema, **acl
        )
        status = inspect_store_acl(
            StoreTarget.postgres(app_dsn, pkg=pkg, name=schema.name), schema, **acl
        )
        ok = ok and status.ready
        owners = sorted({owner or "-" for _table, owner in status.table_owners})
        print(
            f"{pkg}/{schema.name}: ready={status.ready} owners={owners} "
            f"missing_dml={list(status.missing_dml)} "
            f"missing_default_dml={list(status.missing_default_dml)} "
            f"(inspected as {status.current_user})"
        )
    print(f"SCITEX_STORE_DSN={app_dsn}")
    return ok
