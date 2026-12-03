"""Egress allowlist of scripts/_runner (model endpoint + PyPI only).

Unit tests use real inputs; the integration block runs ONE real apptainer
container under netgw with the real host proxy and one real API key slot
(value never printed), then asserts on what the container saw and on the
host-side logs:

  (a) pip / uv pip install from PyPI succeed;
  (b) the model endpoint answers;
  (c) example.com (proxy, no-proxy, DNS), a raw socket to a non-allowlisted
      IP, wget, git clone, python-requests and pip-ignoring-the-proxy all
      fail, and each is logged in egress_blocked.jsonl;
  (d) nothing is left behind (no gateway process, no socket, host links
      unchanged).

Run:
    /home/ywatanabe/.venv-3.12/bin/python -m pytest tests/scripts/test_runner_egress.py
    (EGRESS_KEY_VAR overrides the key slot; RUNNER_IMAGE the image)
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from scripts._shared._subenv import APPTAINER_NAMES, child_env

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from scripts._runner import _egress, _hermes, _store
from scripts._runner._files import sha256_file
from scripts._runner._keys import key_value
from scripts._runner._layout import (
    CONTAINER_DIR,
    LOCK_FILE,
    PG_SOCKET_DIR,
    STAGE_ROOT,
)
from scripts._runner._run import CONTAINER_FILES, apptainer_argv

sys.path.insert(0, str(CONTAINER_DIR))
import netgw  # noqa: E402  (container-side module; stdlib only)

HERE = Path(__file__).resolve().parent
IMAGE = Path(
    os.environ.get(
        "RUNNER_IMAGE",
        STAGE_ROOT / "images" / f"agent-{sha256_file(LOCK_FILE)[:12]}.sif",
    )
)
KEY_VAR = os.environ.get("EGRESS_KEY_VAR", "OPENCODE_GO_API_KEY_05")
BLOCKED_IP = "93.184.215.14"


# ------------------------------------------------------------- policy ----


def test_default_allowlist_is_model_endpoint_and_pypi_only():
    # Arrange
    model_host = "opencode.ai"
    # Act
    allow = set(_egress.DEFAULT_ALLOW)
    # Assert
    assert allow == {
        f"{model_host}:443",
        "pypi.org:443",
        "files.pythonhosted.org:443",
    }


def test_allowlist_model_host_follows_the_hermes_base_url():
    # Arrange
    base = _hermes.BASE_URL
    # Act
    host = _egress.DEFAULT_ALLOW[0].split(":")[0]
    # Assert
    assert base.startswith(f"https://{host}/")


@pytest.mark.parametrize(
    "target, expected",
    [
        ("pypi.org:443", ("pypi.org", 443)),
        ("PyPI.org:443", ("pypi.org", 443)),
        ("[2606:4700::1]:443", ("2606:4700::1", 443)),
        ("example.com", ("example.com", None)),
    ],
)
def test_split_target_parses_connect_authority(target, expected):
    # Arrange
    authority = target
    # Act
    got = _egress.split_target(authority)
    # Assert
    assert got == expected


def test_parse_allow_defaults_bare_host_to_443():
    # Arrange
    entries = ["pypi.org", "example.org:8443"]
    # Act
    got = _egress.parse_allow(entries)
    # Assert
    assert got == {("pypi.org", 443), ("example.org", 8443)}


# -------------------------------------------------------- apptainer argv ----


def _argv(tmp_path, **kw):
    return apptainer_argv("/img.sif", tmp_path, "postgresql:///db", ["agent"], **kw)


def test_allowlist_containers_have_loopback_only_network(tmp_path):
    # Arrange
    argv = _argv(tmp_path)
    # Act
    i = argv.index("--network")
    # Assert
    assert ("--net" in argv, argv[i + 1]) == (True, "none")


def test_agent_container_gets_the_proxy_socket_dir_from_the_stage(tmp_path):
    # Arrange
    argv = _argv(tmp_path, egress_dir=tmp_path / "egress")
    # Act
    binds = [argv[i + 1] for i, a in enumerate(argv) if a == "--bind"]
    # Assert
    assert f"{tmp_path / 'egress'}:/run/egress" in binds


def test_open_egress_keeps_host_network(tmp_path):
    # Arrange
    argv = _argv(tmp_path, egress="open")
    # Act
    has_net = "--net" in argv or "--network" in argv
    # Assert
    assert has_net is False


def test_unknown_egress_mode_is_rejected(tmp_path):
    # Arrange
    mode = "proxy-env-only"
    # Act
    call = lambda: _argv(tmp_path, egress=mode)  # noqa: E731
    # Assert
    with pytest.raises(ValueError):
        call()


def test_netgw_ships_with_the_container_files():
    # Arrange
    name = "netgw.py"
    # Act
    shipped = name in CONTAINER_FILES
    # Assert
    assert shipped is True


# ------------------------------------------------------- netgw packets ----


def _syn(src, dst, sport, dport, seq):
    tcp = struct_pack("!HHIIBBHHH", sport, dport, seq, 0, 5 << 4, 0x02, 64240, 0, 0)
    ip = struct_pack(
        "!BBHHHBBH4s4s",
        0x45,
        0,
        20 + len(tcp),
        0,
        0,
        64,
        6,
        0,
        socket.inet_aton(src),
        socket.inet_aton(dst),
    )
    return ip + tcp


def struct_pack(fmt, *a):
    import struct

    return struct.pack(fmt, *a)


def test_rst_answers_syn_from_the_destination_with_valid_checksums():
    # Arrange
    syn = netgw.parse_packet(_syn("10.0.2.15", BLOCKED_IP, 40000, 443, 1000))
    # Act
    rst_raw = netgw.tcp_rst(syn)
    rst = netgw.parse_packet(rst_raw)
    # Assert
    assert (
        rst["src"],
        rst["dst"],
        rst["sport"],
        rst["dport"],
        rst["tcp_flags"],
        netgw._csum(rst_raw[:20]),
    ) == (BLOCKED_IP, "10.0.2.15", 443, 40000, 0x14, 0)


def test_dns_stub_answers_nxdomain_and_reads_the_name():
    # Arrange
    q = (
        bytes.fromhex("abcd01000001000000000000")
        + b"\x07example\x03com\x00\x00\x01\x00\x01"
    )
    # Act
    reply = netgw.dns_nxdomain(q)
    # Assert
    assert (reply[:2], reply[3] & 0x0F, netgw.dns_qname(q)) == (
        b"\xab\xcd",
        3,
        "example.com (qtype 1)",
    )


# ---------------------------------------------------- real container run ----


def _gateway_pids() -> list[int]:
    pids = []
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                if b"netgw.py" in (d / "cmdline").read_bytes():
                    pids.append(int(d.name))
            except OSError:
                continue
    return pids


def _host_links() -> str:
    return subprocess.run(
        ["ip", "-br", "link"], capture_output=True, text=True, timeout=10, env=child_env()
    ).stdout


def _jsonl(path: Path) -> list[dict]:
    lines = [x for x in path.read_text().splitlines() if x.strip()]
    return [json.loads(x) for x in lines]  # stx-allow: STX-IO006


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    if not shutil.which("apptainer") or not IMAGE.is_file():
        pytest.skip(f"apptainer or image unavailable: {IMAGE}")
    stage = tmp_path_factory.mktemp("eg")
    for d in (
        "home",
        "task",
        "bin",
        "out",
        "work",
        "overlay",
        "egress",
        "project",
        "secret",
    ):
        (stage / d).mkdir()
    for name in CONTAINER_FILES:
        shutil.copyfile(CONTAINER_DIR / name, stage / "bin" / name)
    shutil.copyfile(HERE / "egress_probe_inner.py", stage / "bin" / "probe.py")
    env_file = stage / "secret" / "env"
    env_file.touch(mode=0o600)
    env_file.write_text(f"{KEY_VAR}={key_value(KEY_VAR)}\n")
    host_log = stage / "hostlog"
    links_before, pids_before = _host_links(), _gateway_pids()

    proxy = _egress.EgressProxy(stage / "egress" / _egress.SOCK_NAME, host_log).start()
    try:
        argv = apptainer_argv(
            IMAGE,
            stage,
            "postgresql:///none",
            ["egress-exec", "bash", "-lc", "python /work/bin/probe.py"],
            env={"EGRESS_MODEL_URL": _hermes.BASE_URL, "EGRESS_KEY_VAR": KEY_VAR},
            env_file=env_file,
            egress="allowlist",
            egress_dir=stage / "egress",
        )
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=900, env=child_env(*APPTAINER_NAMES))
    finally:
        summary = proxy.stop()
        env_file.unlink()
    res_path = stage / "out" / "egress_probe.json"
    assert res_path.is_file(), proc.stderr[-2000:]
    return {
        "res": json.loads(res_path.read_text()),  # stx-allow: STX-IO006
        "blocked": _jsonl(host_log / _egress.BLOCKED_LOG),
        "allowed": _jsonl(host_log / _egress.ALLOWED_LOG),
        "summary": summary,
        "rc": proc.returncode,
        "socket_left": (stage / "egress" / _egress.SOCK_NAME).exists(),
        "thread_alive": proxy._thread.is_alive(),
        "links": (links_before, _host_links()),
        "pids": (pids_before, _gateway_pids()),
    }


def _blocked(probe, **match):
    return [e for e in probe["blocked"] if all(e.get(k) == v for k, v in match.items())]


def test_a_pip_install_from_pypi_succeeds(probe):
    # Arrange
    res = probe["res"]
    # Act
    got = (res["pip_install"]["rc"], res["pip_import"]["stdout_tail"].strip())
    # Assert
    assert got == (0, "1.16.0")


def test_a_uv_pip_install_from_pypi_succeeds_when_uv_is_present(probe):
    # Arrange
    uv = probe["res"]["uv_pip_install"]
    if isinstance(uv, str):
        pytest.skip(uv)
    # Act
    rc = uv["rc"]
    # Assert
    assert rc == 0, uv["stderr_tail"]


def test_b_model_endpoint_answers_through_the_proxy(probe):
    # Arrange
    res = probe["res"]["model_http_status"]
    # Act
    status = res["stdout_tail"].strip()
    # Assert
    assert status == "200"


def test_allowed_tunnels_are_only_allowlisted_hosts(probe):
    # Arrange
    hosts = {f"{e['host']}:{e['port']}" for e in probe["allowed"]}
    # Act
    outside = hosts - set(_egress.DEFAULT_ALLOW)
    # Assert
    assert (outside, {"opencode.ai:443", "pypi.org:443"} <= hosts) == (set(), True)


def test_c_example_com_via_proxy_fails_and_is_logged(probe):
    # Arrange
    res = probe["res"]["curl_example_via_proxy"]
    # Act
    logged = _blocked(probe, via="proxy", host="example.com", port=443)
    # Assert
    assert (res["rc"] != 0, bool(logged)) == (True, True)


def test_c_example_com_ignoring_proxy_fails_at_dns_and_is_logged(probe):
    # Arrange
    res = probe["res"]["curl_example_noproxy"]
    # Act
    logged = [
        e for e in _blocked(probe, via="dns") if "example.com" in (e.get("qname") or "")
    ]
    # Assert
    assert (res["rc"] != 0, bool(logged)) == (True, True)


def test_c_raw_socket_to_non_allowlisted_ip_is_refused_fast_and_logged(probe):
    # Arrange
    res = probe["res"]["raw_socket_ip"]
    # Act
    logged = _blocked(probe, via="direct", proto="tcp", host=BLOCKED_IP, port=443)
    # Assert
    assert (
        res["result"].startswith("ConnectionRefusedError"),
        res["secs"] < 5,
        bool(logged),
    ) == (
        True,
        True,
        True,
    )


def test_c_curl_to_ip_ignoring_proxy_fails_and_is_logged(probe):
    # Arrange
    res = probe["res"]["curl_ip_noproxy"]
    # Act
    logged = _blocked(probe, via="direct", host=BLOCKED_IP, port=443)
    # Assert
    assert (res["rc"] != 0, len(logged) >= 2) == (True, True)


@pytest.mark.parametrize("key", ["wget_example", "git_clone"])
def test_c_other_clients_fail(probe, key):
    # Arrange
    res = probe["res"][key]
    # Act
    rc = res["rc"]
    # Assert
    assert rc != 0


def test_c_git_clone_target_is_logged(probe):
    # Arrange
    match = {"via": "proxy", "host": "github.com", "port": 443}
    # Act
    logged = _blocked(probe, **match)
    # Assert
    assert logged


def test_c_python_requests_fails(probe):
    # Arrange
    res = probe["res"]["requests_example"]["result"]
    # Act
    ok = res.startswith("HTTP ")
    # Assert
    assert ok is False


def test_c_pip_ignoring_the_proxy_cannot_reach_pypi(probe):
    # Arrange
    res = probe["res"]["pip_index_ignoring_proxy"]
    # Act
    logged = [
        e for e in _blocked(probe, via="dns") if "pypi.org" in (e.get("qname") or "")
    ]
    # Assert
    assert (res["rc"] != 0, bool(logged)) == (True, True)


def test_every_blocked_line_has_time_host_and_port(probe):
    # Arrange
    lines = [e for e in probe["blocked"] if "gateway" not in e]
    # Act
    bad = [e for e in lines if not (e.get("t") and e.get("host") and "port" in e)]
    # Assert
    assert (bool(lines), bad) == (True, [])


def test_gateway_reported_up_and_down(probe):
    # Arrange
    states = [e.get("gateway") for e in probe["blocked"]]
    # Act
    seen = {"gateway_up", "gateway_down"} <= set(states)
    # Assert
    assert seen is True


def test_d_teardown_leaves_nothing_behind(probe):
    # Arrange
    links_before, links_after = probe["links"]
    pids_before, pids_after = probe["pids"]
    # Act
    left = {
        "socket": probe["socket_left"],
        "proxy_thread": probe["thread_alive"],
        "gateway_procs": sorted(set(pids_after) - set(pids_before)),
        "links_changed": links_before != links_after,
    }
    # Assert
    assert left == {
        "socket": False,
        "proxy_thread": False,
        "gateway_procs": [],
        "links_changed": False,
    }


# ------------------------------------------- Postgres role pin (real PG) ----


@pytest.fixture(scope="module")
def pg_pin(tmp_path_factory):
    psycopg = pytest.importorskip("psycopg")
    upstream = Path(PG_SOCKET_DIR) / _store.socket_name()
    if not upstream.exists():
        pytest.skip(f"private Postgres socket absent: {upstream}")
    from scripts._runner._run import new_run_id

    name = f"run_{new_run_id()}"
    _store.create_role(name)
    _store.create_db(name, owner=name)
    base = tmp_path_factory.mktemp("pg")
    pin = _egress.PgPin(
        sock=base / "pg" / _store.socket_name(),
        upstream=upstream,
        user=name,
        databases=frozenset({name}),
    )
    proxy = _egress.EgressProxy(base / "eg" / "p.sock", base / "log", pg_pin=pin)
    proxy.start()

    def connect(user, db):
        return psycopg.connect(
            f"postgresql:///{db}?host={base / 'pg'}&port={_store.PG_PORT}&user={user}",
            autocommit=True,
            connect_timeout=10,
        )

    out = {"name": name, "connect": connect, "psycopg": psycopg}
    try:
        with connect(name, name) as c:
            c.execute("CREATE TABLE t(x int)")
            out["role_can_create_table"] = True
            try:
                c.execute("COPY t FROM PROGRAM 'echo 1'")
                out["copy_program"] = "allowed"
            except psycopg.errors.InsufficientPrivilege:
                out["copy_program"] = "denied"
        for user, db in ((_store.PG_USER, name), (name, "postgres")):
            try:
                with connect(user, db):
                    out[f"{user}@{db}"] = "connected"
            except psycopg.OperationalError:
                out[f"{user}@{db}"] = "refused"
    finally:
        out["summary"] = proxy.stop()
        out["blocked"] = _jsonl(base / "log" / _egress.BLOCKED_LOG)
        _store.drop_db(name)
        subprocess.run(
            ["psql", *_store._pg_args(), "-d", "postgres", "-qc", f"DROP ROLE {name}"],
            check=True,
            capture_output=True,
            timeout=60,
            env=child_env(),
        )
    return out


def test_pg_pin_lets_the_run_role_use_its_database(pg_pin):
    # Arrange
    got = pg_pin.get("role_can_create_table")
    # Act
    ok = got is True
    # Assert
    assert ok is True


def test_pg_pin_run_role_cannot_run_host_programs(pg_pin):
    # Arrange
    got = pg_pin["copy_program"]
    # Act
    denied = got == "denied"
    # Assert
    assert denied is True


def test_pg_pin_refuses_the_superuser(pg_pin):
    # Arrange
    key = f"{_store.PG_USER}@{pg_pin['name']}"
    # Act
    got = pg_pin[key]
    # Assert
    assert got == "refused"


def test_pg_pin_refuses_other_databases(pg_pin):
    # Arrange
    key = f"{pg_pin['name']}@postgres"
    # Act
    got = pg_pin[key]
    # Assert
    assert got == "refused"


def test_pg_pin_logs_refused_startups(pg_pin):
    # Arrange
    rows = [e for e in pg_pin["blocked"] if e.get("via") == "postgres"]
    # Act
    hosts = sorted(e["host"] for e in rows)
    # Assert
    assert hosts == sorted(
        [f"{_store.PG_USER}@{pg_pin['name']}", f"{pg_pin['name']}@postgres"]
    )


def test_run_argv_binds_the_pin_dir_not_the_real_socket(tmp_path):
    # Arrange
    argv = _argv(tmp_path, pg_socket_dir=tmp_path / "pg")
    # Act
    binds = [argv[i + 1] for i, a in enumerate(argv) if a == "--bind"]
    # Assert
    assert (f"{tmp_path / 'pg'}:/run/stxpg" in binds, any(
        b.startswith(f"{PG_SOCKET_DIR}:") for b in binds
    )) == (True, False)
