"""In-container egress gateway for scripts/_runner. Runs INSIDE apptainer only.

    unshare --user --map-current-user --net --keep-caps \\
        python3 -I netgw.py --sock /run/egress/proxy.sock -- CMD...

The outer container already has ``--net --network none`` (loopback only).
This process sits in a further, private user+network namespace in which it
holds CAP_NET_ADMIN (and nothing outside it), and before starting CMD it:

* brings up ``lo`` and a TUN device ``tun0`` that carries the default IPv4
  and IPv6 routes, so EVERY direct packet (raw sockets, clients that ignore
  HTTP(S)_PROXY) lands here: it is logged (dst host:port, proto, time) and a
  TCP SYN is answered with RST, so a direct connect fails at once with
  ECONNREFUSED instead of hanging. Nothing is ever forwarded from the TUN.
* serves 127.0.0.1:3128 / [::1]:3128 and relays each connection over the
  bound unix socket to the HOST's allowlisting HTTP CONNECT proxy
  (scripts/_runner/_egress.py), which is the only way out.
* answers DNS on the loopback nameservers of /etc/resolv.conf with NXDOMAIN
  and logs each query name (proxied clients never resolve: the host proxy
  resolves allowlisted names itself). Queries to a non-loopback nameserver go
  into the TUN and are logged there.

Every event goes to the host proxy over the same unix socket (first line
``STXLOG``); the host writes it to the run's out_dir/egress_blocked.jsonl,
outside every container mount.

CMD runs with the ambient capability set cleared, no_new_privs set and the
proxy variables exported; this process makes itself non-dumpable so CMD can
neither ptrace it nor read its fds. Exit status = CMD's.

Stdlib only (runs on the image's python with -I).
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import fcntl
import json
import os
import signal
import socket
import struct
import sys
import time

PROXY_PORT = 3128
TUN_NAME = b"tun0"
TUN_V4 = "10.0.2.15"
TUN_V6 = "fd00:5e:9::15"
MAX_EVENTS = 20_000

# ioctl numbers / flags (linux, x86_64 + aarch64 share these)
TUNSETIFF = 0x400454CA
IFF_TUN, IFF_NO_PI = 0x0001, 0x1000
SIOCSIFFLAGS, SIOCGIFFLAGS = 0x8914, 0x8913
SIOCSIFADDR, SIOCSIFNETMASK = 0x8916, 0x891C
SIOCGIFINDEX, SIOCADDRT = 0x8933, 0x890B
IFF_UP, IFF_RUNNING = 0x1, 0x40
RTF_UP = 0x1
PR_SET_PDEATHSIG, PR_SET_DUMPABLE = 1, 4
PR_SET_NO_NEW_PRIVS = 38
PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL = 47, 4

libc = ctypes.CDLL(None, use_errno=True)


def _prctl(*args: int) -> None:
    if libc.prctl(*[ctypes.c_ulong(a) for a in args]) != 0:
        raise OSError(ctypes.get_errno(), f"prctl{args}")


# ------------------------------------------------------------- link setup --


def _ifreq_flags(sock, name: bytes, flags: int | None = None) -> int:
    if flags is None:
        res = fcntl.ioctl(sock, SIOCGIFFLAGS, struct.pack("16sH22x", name, 0))
        return struct.unpack("16sH22x", res)[1]
    fcntl.ioctl(sock, SIOCSIFFLAGS, struct.pack("16sH22x", name, flags))
    return flags


def _sockaddr_in(ip: str) -> bytes:
    return struct.pack("HH4s8x", socket.AF_INET, 0, socket.inet_aton(ip))


def setup_links() -> tuple[int, dict]:
    """lo up; tun0 up with default v4 (+ v6 when possible) routes. -> (tun fd, info)."""
    s4 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    _ifreq_flags(s4, b"lo", _ifreq_flags(s4, b"lo") | IFF_UP)

    tun = os.open("/dev/net/tun", os.O_RDWR)
    fcntl.ioctl(tun, TUNSETIFF, struct.pack("16sH22x", TUN_NAME, IFF_TUN | IFF_NO_PI))
    fcntl.ioctl(
        s4, SIOCSIFADDR, struct.pack("16s16s8x", TUN_NAME, _sockaddr_in(TUN_V4))
    )
    fcntl.ioctl(
        s4,
        SIOCSIFNETMASK,
        struct.pack("16s16s8x", TUN_NAME, _sockaddr_in("255.255.255.0")),
    )
    _ifreq_flags(s4, TUN_NAME, _ifreq_flags(s4, TUN_NAME) | IFF_UP | IFF_RUNNING)

    dev = ctypes.create_string_buffer(TUN_NAME)
    zero = _sockaddr_in("0.0.0.0")
    rt = struct.pack(
        "@L16s16s16sHhLPhPLLH0L",
        0,
        zero,
        zero,
        zero,
        RTF_UP,
        0,
        0,
        0,
        0,
        ctypes.addressof(dev),
        0,
        0,
        0,
    )
    fcntl.ioctl(s4, SIOCADDRT, rt)
    info = {"tun": TUN_NAME.decode(), "v4_default_route": True}

    try:  # IPv6: optional (the netns has no other v6 route, so v6 is blocked anyway)
        s6 = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
        idx = struct.unpack(
            "16si20x", fcntl.ioctl(s4, SIOCGIFINDEX, struct.pack("16s24x", TUN_NAME))
        )[1]
        addr = socket.inet_pton(socket.AF_INET6, TUN_V6)
        fcntl.ioctl(s6, SIOCSIFADDR, struct.pack("16sIi", addr, 64, idx))
        any6 = bytes(16)
        fcntl.ioctl(
            s6,
            SIOCADDRT,
            struct.pack(
                "@16s16s16sIHHILIi", any6, any6, any6, 0, 0, 0, 1, 0, RTF_UP, idx
            ),
        )
        info["v6_default_route"] = True
    except OSError as exc:
        info["v6_default_route"] = False
        info["v6_error"] = str(exc)
    return tun, info


# --------------------------------------------------------- packet parsing --


def _csum(data: bytes) -> int:
    if len(data) % 2:
        data += b"\0"
    s = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return ~s & 0xFFFF


def dns_qname(payload: bytes) -> str | None:
    """Query name of a DNS message, or None if it does not parse."""
    try:
        i, labels = 12, []
        while payload[i]:
            n = payload[i]
            if n & 0xC0:
                return None
            labels.append(payload[i + 1 : i + 1 + n].decode("ascii", "replace"))
            i += 1 + n
        qtype = struct.unpack("!H", payload[i + 1 : i + 3])[0]
        return ".".join(labels) + f" (qtype {qtype})"
    except (IndexError, struct.error):
        return None


def dns_nxdomain(query: bytes) -> bytes | None:
    """NXDOMAIN reply echoing the question; None if ``query`` is not a query."""
    if len(query) < 12:
        return None
    qid, flags, qd = struct.unpack("!HHH", query[:6])
    if flags & 0x8000:
        return None
    i = 12
    for _ in range(qd):
        while i < len(query) and query[i]:
            i += 1 + query[i]
        i += 5
    rflags = 0x8000 | (flags & 0x7900) | 0x0080 | 3
    return struct.pack("!HHHHHH", qid, rflags, qd, 0, 0, 0) + query[12:i]


def parse_packet(pkt: bytes) -> dict | None:
    """{'ver','proto','src','dst','sport','dport','tcp_flags','seq','l4','hdr'}."""
    if not pkt:
        return None
    ver = pkt[0] >> 4
    if ver == 4 and len(pkt) >= 20:
        ihl = (pkt[0] & 0xF) * 4
        proto = pkt[9]
        src, dst = (
            socket.inet_ntop(socket.AF_INET, pkt[12:16]),
            socket.inet_ntop(socket.AF_INET, pkt[16:20]),
        )
        l4 = pkt[ihl:]
    elif ver == 6 and len(pkt) >= 40:
        proto = pkt[6]
        src, dst = (
            socket.inet_ntop(socket.AF_INET6, pkt[8:24]),
            socket.inet_ntop(socket.AF_INET6, pkt[24:40]),
        )
        l4 = pkt[40:]  # extension headers are not walked (reported as their proto)
    else:
        return None
    out = {"ver": ver, "proto": proto, "src": src, "dst": dst, "l4": l4, "raw": pkt}
    if proto in (6, 17) and len(l4) >= 8:
        out["sport"], out["dport"] = struct.unpack("!HH", l4[:4])
    if proto == 6 and len(l4) >= 20:
        out["seq"] = struct.unpack("!I", l4[4:8])[0]
        out["tcp_flags"] = l4[13]
    return out


def tcp_rst(p: dict) -> bytes:
    """RST|ACK answering a SYN, as if from the destination."""
    ack = (p["seq"] + 1) & 0xFFFFFFFF
    tcp = struct.pack(
        "!HHIIBBHHH", p["dport"], p["sport"], 0, ack, 5 << 4, 0x14, 0, 0, 0
    )
    if p["ver"] == 4:
        src, dst = socket.inet_aton(p["dst"]), socket.inet_aton(p["src"])
        pseudo = src + dst + struct.pack("!BBH", 0, 6, len(tcp))
        tcp = tcp[:16] + struct.pack("!H", _csum(pseudo + tcp)) + tcp[18:]
        ip = struct.pack(
            "!BBHHHBBH4s4s", 0x45, 0, 20 + len(tcp), 0, 0, 64, 6, 0, src, dst
        )
        ip = ip[:10] + struct.pack("!H", _csum(ip)) + ip[12:]
        return ip + tcp
    src = socket.inet_pton(socket.AF_INET6, p["dst"])
    dst = socket.inet_pton(socket.AF_INET6, p["src"])
    pseudo = src + dst + struct.pack("!I3xB", len(tcp), 6)
    tcp = tcp[:16] + struct.pack("!H", _csum(pseudo + tcp)) + tcp[18:]
    ip = struct.pack("!IHBB16s16s", 6 << 28, len(tcp), 6, 64, src, dst)
    return ip + tcp


PROTO_NAMES = {1: "icmp", 6: "tcp", 17: "udp", 58: "icmpv6"}


# ------------------------------------------------------------------ main --


class Gateway:
    def __init__(self, sock_path: str):
        self.sock_path = sock_path
        self.log_writer: asyncio.StreamWriter | None = None
        self.n_events = 0

    def event(self, **ev) -> None:
        self.n_events += 1
        if self.n_events > MAX_EVENTS:
            if self.n_events == MAX_EVENTS + 1:
                ev = {"event": "log_truncated", "after": MAX_EVENTS}
            else:
                return
        ev.setdefault(
            "t",
            time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
            + f".{int(time.time() * 1_000) % 1_000:03d}Z",
        )
        self.log_writer.write((json.dumps(ev) + "\n").encode())  # stx-allow: STX-IO006 (wire line)

    async def open_log(self) -> None:
        _, self.log_writer = await asyncio.open_unix_connection(self.sock_path)
        self.log_writer.write(b"STXLOG\n")
        await self.log_writer.drain()

    # -- TUN: log + refuse every direct packet ------------------------------
    def on_tun(self, fd: int) -> None:
        try:
            pkt = os.read(fd, 65_535)
        except BlockingIOError:
            return
        p = parse_packet(pkt)
        if p is None:
            return
        proto = PROTO_NAMES.get(p["proto"], str(p["proto"]))
        if p["proto"] == 6:
            flags = p.get("tcp_flags", 0)
            if not (flags & 0x02) or (flags & 0x10):  # only log/answer SYNs
                return
            self.event(
                event="blocked",
                via="direct",
                proto="tcp",
                host=p["dst"],
                port=p["dport"],
            )
            os.write(fd, tcp_rst(p))
        elif p["proto"] == 17 and p.get("dport") == 53:
            self.event(
                event="blocked",
                via="dns",
                proto="udp",
                host=p["dst"],
                port=53,
                qname=dns_qname(p["l4"][8:]),
            )
        elif p["proto"] in (58,) and len(p["l4"]) and p["l4"][0] in (133, 135, 143):
            return  # IPv6 neighbour/router solicitation, MLD: link noise, not egress
        else:
            self.event(
                event="blocked",
                via="direct",
                proto=proto,
                host=p["dst"],
                port=p.get("dport"),
            )

    # -- the one way out: relay to the host proxy ---------------------------
    async def relay(self, cr: asyncio.StreamReader, cw: asyncio.StreamWriter) -> None:
        try:
            ur, uw = await asyncio.open_unix_connection(self.sock_path)
        except OSError as exc:
            self.event(event="error", via="relay", error=str(exc))
            cw.close()
            return

        async def pipe(r, w):
            try:
                while data := await r.read(65_536):
                    w.write(data)
                    await w.drain()
                if w.can_write_eof():
                    w.write_eof()
            except (ConnectionError, OSError):
                pass

        await asyncio.gather(pipe(cr, uw), pipe(ur, cw))
        for w in (cw, uw):
            w.close()

    async def run(self, cmd: list[str], tun: int, info: dict) -> int:
        loop = asyncio.get_running_loop()
        await self.open_log()
        self.event(event="gateway_up", **info)
        os.set_blocking(tun, False)
        loop.add_reader(tun, self.on_tun, tun)

        servers = [await asyncio.start_server(self.relay, "127.0.0.1", PROXY_PORT)]
        try:
            servers.append(await asyncio.start_server(self.relay, "::1", PROXY_PORT))
        except OSError:
            pass

        gw = self

        class Dns(asyncio.DatagramProtocol):
            def connection_made(self, transport):
                self.t = transport

            def datagram_received(self, data, addr):
                gw.event(
                    event="blocked",
                    via="dns",
                    proto="udp",
                    host=self.ns,
                    port=53,
                    qname=dns_qname(data),
                )
                reply = dns_nxdomain(data)
                if reply:
                    self.t.sendto(reply, addr)

        for ns in loopback_nameservers():
            try:
                fam = socket.AF_INET6 if ":" in ns else socket.AF_INET
                proto = Dns()
                proto.ns = ns
                await loop.create_datagram_endpoint(
                    lambda p=proto: p, local_addr=(ns, 53), family=fam
                )
            except OSError as exc:
                self.event(event="error", via="dns_stub", host=ns, error=str(exc))

        proxy = f"http://127.0.0.1:{PROXY_PORT}"
        env = dict(os.environ)
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            env[k] = proxy
        env["NO_PROXY"] = env["no_proxy"] = "localhost,127.0.0.1,::1"
        for k in ("ALL_PROXY", "all_proxy"):
            env.pop(k, None)

        def child_setup():
            _prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL, 0, 0, 0)
            _prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)
            _prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0)

        proc = await asyncio.create_subprocess_exec(
            *cmd, env=env, preexec_fn=child_setup, stdin=None, stdout=None, stderr=None
        )
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            loop.add_signal_handler(sig, proc.send_signal, sig)
        rc = await proc.wait()
        self.event(event="gateway_down", child_exit=rc)
        await self.log_writer.drain()
        self.log_writer.close()
        for s in servers:
            s.close()
        return rc


def loopback_nameservers(path: str = "/etc/resolv.conf") -> list[str]:
    out = []
    try:
        lines = open(path).read().splitlines()
    except OSError:
        return out
    for line in lines:
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "nameserver":
            ns = parts[1]
            if ns.startswith("127.") or ns == "::1":
                out.append(ns)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sock", required=True, help="host proxy unix socket")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args(argv)
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        ap.error("no command")
    _prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)
    try:
        tun, info = setup_links()
    except OSError as exc:
        print(f"[netgw] network setup failed: {exc}", file=sys.stderr)
        return 97
    try:
        return asyncio.run(Gateway(a.sock).run(cmd, tun, info))
    except OSError as exc:
        print(f"[netgw] gateway failed: {exc}", file=sys.stderr)
        return 98


if __name__ == "__main__":
    sys.exit(main())
