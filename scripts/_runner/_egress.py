"""Solver egress policy: model endpoint + package indexes only (operator, 2026-11-17).

Mechanism (``egress="allowlist"``, the default):

* Every container of a run starts with ``--net --network none`` (loopback
  only; unprivileged in apptainer).
* The agent step additionally runs under ``container/netgw.py`` inside a
  private user+network namespace (``unshare`` works inside apptainer because
  the host's AppArmor ``apptainer`` profile is inherited; the host itself
  forbids unprivileged user namespaces). netgw puts a TUN device on the
  default route so every direct packet is logged and refused, answers DNS
  with NXDOMAIN (logged), and relays 127.0.0.1:3128 over a bound unix socket
  to :class:`EgressProxy` on the HOST.
* :class:`EgressProxy` is a CONNECT-only HTTP proxy (thread in the runner
  process) that tunnels to ``host:port`` pairs in the allowlist and refuses
  (403) and logs everything else. It resolves allowlisted names itself;
  nothing in the container ever resolves a name.

* The store socket bound into the containers is not the private Postgres'
  own but a per-run relay (:class:`PgPin`) that admits only the run's
  NOSUPERUSER role on the run's database: a superuser could otherwise run
  ``COPY ... PROGRAM`` on the host, with the host's network.

No host network state is touched (no iptables, no netns, no sudo): the
namespaces die with the container, the proxy thread with the run, and the
socket with the stage.

Logs (host-side, in out_dir, never inside a container mount):
``egress_blocked.jsonl`` (one line per refused attempt: time, host, port,
via=proxy|direct|dns) and ``egress_allowed.jsonl`` (one line per tunnel:
time, host, port; no paths). A same-uid agent can reach the proxy socket and
so could APPEND forged lines, but cannot remove or rewrite logged ones nor
reach a host outside the allowlist.

``egress="open"`` (debugging only) skips all of the above and is recorded in
result.json.
"""

from __future__ import annotations

import asyncio
import json
import struct
import threading
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from ._hermes import BASE_URL

MODES = ("allowlist", "open")
#: The model endpoint (from the Hermes profile) and the PyPI index + files.
#: The agent image has no conda, so no conda channels.
DEFAULT_ALLOW = (
    f"{urlparse(BASE_URL).hostname}:443",
    "pypi.org:443",
    "files.pythonhosted.org:443",
)
C_EGRESS_DIR = "/run/egress"
#: --containall gives a minimal /dev; netgw needs the TUN clone device.
TUN_DEVICE = "/dev/net/tun"
SOCK_NAME = "proxy.sock"
BLOCKED_LOG = "egress_blocked.jsonl"
ALLOWED_LOG = "egress_allowed.jsonl"
DNS_POLICY = (
    "no resolution inside the container: the loopback nameserver is answered "
    "NXDOMAIN by netgw and every query name is logged (via=dns); proxied "
    "clients send the host name in CONNECT and the host proxy resolves only "
    "allowlisted names"
)
MAX_HEAD = 16_384
CONNECT_TIMEOUT_S = 30


def _now() -> str:
    t = time.time()
    return (
        time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t))
        + f".{int(t * 1_000) % 1_000:03d}Z"
    )


def parse_allow(entries) -> frozenset[tuple[str, int]]:
    """{"host:port", ...} -> {(host, port)}; a bare host means port 443."""
    out = set()
    for e in entries:
        host, _, port = e.strip().lower().rpartition(":")
        if not host:
            host, port = port, "443"
        out.add((host, int(port)))
    return frozenset(out)


def split_target(target: str) -> tuple[str, int | None]:
    """CONNECT authority -> (host, port); IPv6 literals keep no brackets."""
    target = target.strip().lower()
    if target.startswith("["):
        host, _, rest = target[1:].partition("]")
        port = rest.lstrip(":")
    else:
        host, _, port = target.rpartition(":")
        if not host:
            host, port = port, ""
    return host, int(port) if port.isdigit() else None


#: PostgreSQL wire constants (protocol 3.0 startup / negotiation codes).
PG_PROTO_3 = 196_608
PG_SSL_REQUEST, PG_GSSENC_REQUEST, PG_CANCEL = 80_877_103, 80_877_104, 80_877_102


@dataclass(frozen=True)
class PgPin:
    """Role/database pin for the store socket bound into the containers.

    The private Postgres trusts every local connection and its admin role is a
    superuser, and a superuser runs ``COPY ... PROGRAM`` ON THE HOST, with
    the host's network (measured 2026-11-17: an HTTPS GET to example.com
    from a ``--network none`` container). So the containers never get the
    real socket: they get ``sock`` (named ``.s.PGSQL.<port>`` in its own
    dir), whose relay admits only ``user`` (a per-run NOSUPERUSER role) on
    ``databases`` and logs every other startup as blocked (via=postgres).
    """

    sock: Path
    upstream: Path
    user: str
    databases: frozenset[str]


def _pg_error(msg: str) -> bytes:
    body = b"SFATAL\0C28000\0M" + msg.encode() + b"\0\0"
    return b"E" + struct.pack("!i", 4 + len(body)) + body


async def _pipe(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    try:
        while data := await r.read(65_536):
            w.write(data)
            await w.drain()
        if w.can_write_eof():
            w.write_eof()
    except (ConnectionError, OSError):
        pass


class EgressProxy:
    """Host side of the policy, in one thread: the CONNECT-only allowlisting
    proxy on a unix socket and, optionally, the Postgres role pin."""

    def __init__(
        self,
        sock_path: str | Path,
        out_dir: str | Path,
        allow=DEFAULT_ALLOW,
        pg_pin: PgPin | None = None,
    ):
        self.sock_path = Path(sock_path)
        self.pg_pin = pg_pin
        for sp in (self.sock_path, pg_pin.sock if pg_pin else None):
            if sp is not None and len(str(sp)) > 100:
                raise ValueError(f"unix socket path too long: {sp}")
        self.out_dir = Path(out_dir)
        self.allow = parse_allow(allow)
        self.allow_list = sorted(f"{h}:{p}" for h, p in self.allow)
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._error: BaseException | None = None
        self._tasks: set[asyncio.Task] = set()
        self.blocked = Counter()
        self.allowed = Counter()
        self.netns_events = Counter()
        self.pg_sessions = 0

    # -- logging ---------------------------------------------------------
    def _write(self, name: str, ev: dict) -> None:
        line = json.dumps(ev, sort_keys=True)  # stx-allow: STX-IO006 (jsonl)
        with self._lock, open(self.out_dir / name, "a") as fh:
            fh.write(line + "\n")

    def log_blocked(self, **ev) -> None:
        ev.setdefault("t", _now())
        self.blocked[f"{ev.get('host')}:{ev.get('port')}"] += 1
        self._write(BLOCKED_LOG, ev)

    def log_allowed(self, host: str, port: int) -> None:
        self.allowed[f"{host}:{port}"] += 1
        self._write(ALLOWED_LOG, {"t": _now(), "host": host, "port": port})

    # -- protocol ----------------------------------------------------------
    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        task = asyncio.current_task()
        self._tasks.add(task)
        try:
            first = await reader.readline()
            if first.strip() == b"STXLOG":
                await self._gateway_events(reader)
                return
            await self._request(first, reader, writer)
        except (
            ConnectionError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
            ValueError,
        ):
            pass
        finally:
            self._tasks.discard(task)
            writer.close()

    async def _gateway_events(self, reader: asyncio.StreamReader) -> None:
        """Events from netgw (blocked direct/DNS attempts, gateway state)."""
        while line := await reader.readline():
            try:
                ev = json.loads(line)  # stx-allow: STX-IO006 (wire line)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            kind = ev.pop("event", None)
            self.netns_events[kind] += 1
            if kind == "blocked":
                self.log_blocked(**ev)
            else:
                self._write(
                    BLOCKED_LOG, {"t": ev.pop("t", _now()), "gateway": kind, **ev}
                )

    async def _request(self, first: bytes, reader, writer) -> None:
        head = first
        while not head.endswith(b"\r\n\r\n") and not head.endswith(b"\n\n"):
            line = await reader.readline()
            if not line:
                return
            head += line
            if len(head) > MAX_HEAD:
                return
        parts = first.decode("latin-1").split()
        method = parts[0].upper() if parts else ""
        target = parts[1] if len(parts) > 1 else ""
        if method == "CONNECT":
            host, port = split_target(target)
        else:  # absolute-form plain HTTP: refused (allowlist is TLS-only)
            u = urlparse(target)
            host, port = (
                u.hostname or "",
                u.port or (80 if u.scheme == "http" else None),
            )
        if (host, port) not in self.allow or method != "CONNECT":
            self.log_blocked(via="proxy", method=method, host=host, port=port)
            writer.write(
                b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            )
            await writer.drain()
            return
        try:
            ur, uw = await asyncio.wait_for(
                asyncio.open_connection(host, port), CONNECT_TIMEOUT_S
            )
        except (TimeoutError, OSError) as exc:
            self._write(
                ALLOWED_LOG,
                {"t": _now(), "host": host, "port": port, "error": type(exc).__name__},
            )
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            return
        self.log_allowed(host, port)
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await writer.drain()
        try:
            await asyncio.gather(_pipe(reader, uw), _pipe(ur, writer))
        finally:
            uw.close()

    # -- Postgres role pin -------------------------------------------------
    async def _handle_pg(self, reader, writer) -> None:
        task = asyncio.current_task()
        self._tasks.add(task)
        pin = self.pg_pin
        try:
            while True:
                hdr = await reader.readexactly(8)
                n, code = struct.unpack("!ii", hdr)
                if not 8 <= n <= 10_000:
                    return
                body = await reader.readexactly(n - 8)
                if code not in (PG_SSL_REQUEST, PG_GSSENC_REQUEST):
                    break
                writer.write(b"N")  # no SSL/GSS on a unix socket
                await writer.drain()
            if code == PG_PROTO_3:
                kv = body.split(b"\0")
                params = {
                    kv[i].decode("utf-8", "replace"): kv[i + 1].decode(
                        "utf-8", "replace"
                    )
                    for i in range(0, len(kv) - 1, 2)
                    if kv[i]
                }
                user = params.get("user", "")
                database = params.get("database") or user
                if user != pin.user or database not in pin.databases:
                    self.log_blocked(
                        via="postgres", host=f"{user}@{database}", port=None
                    )
                    writer.write(_pg_error("role/database not permitted"))
                    await writer.drain()
                    return
                self.pg_sessions += 1
            elif code != PG_CANCEL:
                return
            ur, uw = await asyncio.open_unix_connection(str(pin.upstream))
            uw.write(hdr + body)
            await uw.drain()
            try:
                await asyncio.gather(_pipe(reader, uw), _pipe(ur, writer))
            finally:
                uw.close()
        except (ConnectionError, asyncio.IncompleteReadError, OSError):
            pass
        finally:
            self._tasks.discard(task)
            writer.close()

    # -- lifecycle -----------------------------------------------------------
    def _serve(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        servers = []
        try:
            servers.append(
                loop.run_until_complete(
                    asyncio.start_unix_server(self._handle, path=str(self.sock_path))
                )
            )
            if self.pg_pin is not None:
                servers.append(
                    loop.run_until_complete(
                        asyncio.start_unix_server(
                            self._handle_pg, path=str(self.pg_pin.sock)
                        )
                    )
                )
        except BaseException as exc:  # reported by start()
            self._error = exc
            for srv in servers:
                srv.close()
            self._ready.set()
            loop.close()
            return
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            loop.run_until_complete(self._shutdown(servers))
            loop.close()

    async def _shutdown(self, servers: list[asyncio.AbstractServer]) -> None:
        for srv in servers:
            srv.close()
        for t in list(self._tasks):
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        for srv in servers:
            await srv.wait_closed()

    def start(self) -> EgressProxy:
        self.sock_path.parent.mkdir(parents=True, exist_ok=True)
        if self.pg_pin is not None:
            self.pg_pin.sock.parent.mkdir(parents=True, exist_ok=True)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        for name in (BLOCKED_LOG, ALLOWED_LOG):
            (self.out_dir / name).touch()
        self._thread = threading.Thread(
            target=self._serve, name="egress-proxy", daemon=True
        )
        self._thread.start()
        self._ready.wait(10)
        if self._error is not None or not self.sock_path.exists():
            raise RuntimeError(f"egress proxy failed to start: {self._error}")
        return self

    def stop(self) -> dict:
        if self._loop is not None and self._thread is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(10)
        self.sock_path.unlink(missing_ok=True)
        if self.pg_pin is not None:
            self.pg_pin.sock.unlink(missing_ok=True)
        return self.summary()

    def summary(self) -> dict:
        return {
            "mode": "allowlist",
            "allow": self.allow_list,
            "dns": DNS_POLICY,
            "blocked_total": sum(self.blocked.values()),
            "blocked": dict(self.blocked.most_common(50)),
            "allowed": dict(self.allowed),
            "gateway_events": dict(self.netns_events),
            "postgres_pin": (
                {
                    "user": self.pg_pin.user,
                    "databases": sorted(self.pg_pin.databases),
                    "sessions": self.pg_sessions,
                }
                if self.pg_pin
                else None
            ),
            "logs": [BLOCKED_LOG, ALLOWED_LOG],
        }


OPEN_SUMMARY = {
    "mode": "open",
    "warning": "debugging only: the container had the host network and no logging",
}
