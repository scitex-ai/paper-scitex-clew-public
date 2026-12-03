"""Refuse any store DSN that is not this paper's private store.

scitex-writer >= 2.44 renders claims through scitex-clew, which opens THE
store ``scitex_dev.store.host_store()`` resolves. With ``SCITEX_STORE_DSN``
unset that is the FLEET store (``fleet-store-host:55432``), and the first
compile copies ``claims.json`` into it. So the compile path must name the
private store explicitly, and this check refuses everything else:

* unset or empty;
* not a ``postgres://`` / ``postgresql://`` URI;
* host ``fleet-store-host`` (in the netloc or a ``host=`` parameter);
* port 55432 (the fleet port, in the netloc or a ``port=`` parameter);
* no explicit host or no explicit port: libpq would then fill them from
  ``PGHOST`` / ``PGPORT``, which this check cannot see.

Stdlib only, so ``make`` can run it before any SciTeX package is imported.
Messages name host, port and database only, never a password.
"""

from __future__ import annotations

import os
from urllib.parse import parse_qs, quote, unquote, urlsplit

ENV = "SCITEX_STORE_DSN"
FLEET_HOST = "fleet-store-host"
FLEET_PORT = 55432  # stx-allow: STX-NL001 (a port)

#: The private cluster (UNIX socket only, ``listen_addresses=''``).
PRIVATE_PORT = 55999  # stx-allow: STX-NL001 (a port)
DATABASE = "paper_scitex_clew"
#: Paper-scoped owner / DML roles. NOT scitex_dev's defaults
#: (``scitex_store_owner`` / ``scitex_rw``): scitex_dev looks those two names
#: up CLUSTER-WIDE in ``pg_roles``, and once both exist every database on the
#: cluster is "managed" -- a fresh per-run database then refuses Store() DDL.
#: Creating them on the shared private cluster broke the E2/E3/E5 harnesses.
OWNER_ROLE = "paper_scitex_clew_owner"
WRITER_ROLE = "paper_scitex_clew_rw"
#: scitex_dev's cluster-wide managed-contract role names, never created here.
CLUSTER_MANAGED_ROLES = ("scitex_store_owner", "scitex_rw")
APP_ROLE = "ywatanabe__cli"


class UnsafeStoreError(ValueError):
    """The DSN could reach a shared store, or cannot be shown not to."""


def socket_dsn(socket_dir: str, port: int, user: str, database: str) -> str:
    """A libpq URI for a UNIX-socket cluster: no TCP, no password."""
    return (
        f"postgresql://{quote(user)}@/{quote(database)}"
        f"?host={quote(socket_dir, safe='/')}&port={int(port)}"
    )


def _describe(host: str | None, port: str | None, database: str) -> str:
    return f"host={host or '?'} port={port or '?'} db={database or '?'}"


def check_private_dsn(dsn: str | None) -> str:
    """Return a credential-free description of ``dsn`` or raise UnsafeStoreError."""
    if not dsn or not dsn.strip():
        raise UnsafeStoreError(
            f"{ENV} is unset. Compiling without it writes this paper's claims to "
            f"the fleet store ({FLEET_HOST}:{FLEET_PORT}). Set it to the private "
            f"store, e.g. "
            f"{socket_dsn('/run/user/<uid>/stxpg', PRIVATE_PORT, APP_ROLE, DATABASE)}"
        )
    parts = urlsplit(dsn.strip())
    if parts.scheme not in ("postgres", "postgresql"):
        raise UnsafeStoreError(f"{ENV} is not a postgres:// or postgresql:// URI.")
    query = parse_qs(parts.query)
    hosts = [h for h in [parts.hostname, *query.get("host", [])] if h]
    try:
        netloc_port = parts.port
    except ValueError as exc:
        raise UnsafeStoreError(f"{ENV} has an unparsable port.") from exc
    ports = [str(p) for p in [netloc_port, *query.get("port", [])] if p]
    database = unquote(parts.path.lstrip("/")) or query.get("dbname", [""])[0]
    where = _describe(",".join(hosts), ",".join(ports), database)
    for host in hosts:
        if FLEET_HOST in host.lower():
            raise UnsafeStoreError(f"{ENV} points at the fleet store ({where}).")
    for port in ports:
        for one in port.split(","):
            if one.strip() == str(FLEET_PORT):
                raise UnsafeStoreError(
                    f"{ENV} uses the fleet port {FLEET_PORT} ({where})."
                )
    if not hosts:
        raise UnsafeStoreError(
            f"{ENV} names no host; libpq would take PGHOST ({where})."
        )
    if not ports:
        raise UnsafeStoreError(
            f"{ENV} names no port; libpq would take PGPORT ({where})."
        )
    return where


def check_environment(environ: dict[str, str] | None = None) -> str:
    """``check_private_dsn`` on ``SCITEX_STORE_DSN`` of ``environ``."""
    env = os.environ if environ is None else environ
    return check_private_dsn(env.get(ENV))
