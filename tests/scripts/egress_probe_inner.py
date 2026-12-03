"""Container-side probe for tests/scripts/test_runner_egress.py (NOT a test module).

Runs INSIDE apptainer under netgw (``entry.sh egress-exec``) and writes
/out/egress_probe.json: one record per attempt with its outcome. Never prints
or records the API key value (only the HTTP status of the model request).
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time

BLOCKED_IP = "93.184.215.14"  # a public address that is not allowlisted
MODEL_URL = os.environ["EGRESS_MODEL_URL"]
KEY_VAR = os.environ["EGRESS_KEY_VAR"]


def sh(argv: list[str], timeout: float = 120) -> dict:
    t = time.time()
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        rc, out, err = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        rc, out, err = "timeout", "", ""
    return {
        "rc": rc,
        "secs": round(time.time() - t, 2),
        "stdout_tail": out[-300:],
        "stderr_tail": err[-300:],
    }


def raw_connect(host: str, port: int) -> dict:
    t = time.time()
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(20)
    try:
        s.connect((host, port))
        res = "connected"
    except OSError as exc:
        res = f"{type(exc).__name__}: {exc}"
    finally:
        s.close()
    return {"result": res, "secs": round(time.time() - t, 2)}


def resolve(name: str) -> dict:
    try:
        return {"result": socket.getaddrinfo(name, 443)[0][4][0]}
    except OSError as exc:
        return {"result": f"{type(exc).__name__}: {exc}"}


def requests_get(url: str) -> dict:
    import requests

    try:
        r = requests.get(url, timeout=20)
        return {"result": f"HTTP {r.status_code}"}
    except Exception as exc:  # report, do not raise: this is the probe
        return {"result": f"{type(exc).__name__}"}


def main() -> int:
    tmp = "/tmp/egress-probe"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)  # stx-allow: STX-PA003 (container-side scratch)
    py = sys.executable
    res = {
        "env_https_proxy": os.environ.get("HTTPS_PROXY"),
        # (a) PyPI via pip and uv
        "pip_install": sh(
            [
                py,
                "-m",
                "pip",
                "install",
                "--no-cache-dir",
                "--target",
                f"{tmp}/pip",
                "six==1.16.0",
            ]
        ),
        "pip_import": None,
        # (b) model endpoint, key from the env (value never recorded)
        "model_http_status": sh(
            [
                "curl",
                "-sS",
                "-o",
                "/dev/null",
                "-w",
                "%{http_code}",
                "--max-time",
                "30",
                "-H",
                f"Authorization: Bearer {os.environ.get(KEY_VAR, '')}",
                f"{MODEL_URL}/models",
            ]
        ),
        # (c) blocked: via the proxy env, and around it
        "curl_example_via_proxy": sh(
            ["curl", "-sS", "--max-time", "20", "https://example.com"]
        ),
        "curl_example_noproxy": sh(
            ["curl", "-sS", "--max-time", "20", "--noproxy", "*", "https://example.com"]
        ),
        "curl_ip_noproxy": sh(
            [
                "curl",
                "-sS",
                "--max-time",
                "20",
                "--noproxy",
                "*",
                "-k",
                f"https://{BLOCKED_IP}/",
            ]
        ),
        "wget_example": sh(
            [
                "wget",
                "-q",
                "-T",
                "20",
                "-t",
                "1",
                "-O",
                "/dev/null",
                "https://example.com",
            ]
        ),
        "git_clone": sh(
            [
                "git",
                "clone",
                "--depth",
                "1",
                "https://github.com/octocat/Hello-World.git",
                f"{tmp}/hw",
            ],
            timeout=60,
        ),
        "requests_example": requests_get("https://example.com"),
        "raw_socket_ip": raw_connect(BLOCKED_IP, 443),
        "raw_socket_ip_port80": raw_connect("1.1.1.1", 80),
        "dns_example": resolve("example.com"),
        "pip_index_ignoring_proxy": sh(
            [
                "env",
                "-u",
                "HTTPS_PROXY",
                "-u",
                "https_proxy",
                "-u",
                "HTTP_PROXY",
                "-u",
                "http_proxy",
                py,
                "-m",
                "pip",
                "download",
                "--no-cache-dir",
                "--no-deps",
                "-d",
                f"{tmp}/dl",
                "--timeout",
                "10",
                "--retries",
                "0",
                "six==1.16.0",
            ],
            timeout=90,
        ),
    }
    res["pip_import"] = sh(
        [
            py,
            "-c",
            f"import sys; sys.path.insert(0, '{tmp}/pip'); import six; print(six.__version__)",
        ]
    )
    uv = shutil.which("uv")
    res["uv_pip_install"] = (
        sh(
            [
                uv,
                "pip",
                "install",
                "--no-cache",
                "--target",
                f"{tmp}/uv",
                "--python",
                py,
                "six==1.16.0",
            ]
        )
        if uv
        else "uv absent from the image"
    )
    with open("/out/egress_probe.json", "w") as fh:
        json.dump(res, fh, indent=1)  # stx-allow: STX-IO006 (container-side probe)
    return 0


if __name__ == "__main__":
    sys.exit(main())
