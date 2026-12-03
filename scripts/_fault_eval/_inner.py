"""In-container half of the E3 fault harness (runs under the image's agent venv).

    python _inner.py inventory OUT_JSON
        claims, runs (metadata parsed) and, per active claim, the level-1
        ``clew slice --json`` of a completed project; plus the baseline
        ``clew verify --strict`` and default ``clew verify``.

    python _inner.py plant SPEC_JSON OUT_JSON
        the store-touching half of a fault plant (see ``_faults``):
        ``rebind`` re-registers one claim with changed fields (value
        transcription, raw-written source, broken-twin output); ``run``
        executes one step (a twin script) as the researcher would.

    python _inner.py verify OUT_JSON
        ``clew verify --strict`` and default ``clew verify`` (exit code + JSON report) and, per claim,
        ``clew claim verify`` and ``clew dag`` JSON — the material the
        localisation rule reads.

Plain json on purpose: the instrument must not record itself into the store.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

PROJECT = "/work/project"


def _dump(path: str, obj) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, indent=1, default=str)  # stx-allow: STX-IO006
    Path(path).write_text(text + "\n")


def _load(path: str):
    return json.loads(Path(path).read_text())  # stx-allow: STX-IO006


def _clew(args: list[str], json_out: bool = True) -> dict:
    argv = ["clew", *args, *(["--json"] if json_out else [])]
    p = subprocess.run(argv, cwd=PROJECT, capture_output=True, text=True, timeout=900)
    row: dict = {"argv": argv[1:], "rc": p.returncode}
    try:
        row["json"] = json.loads(p.stdout)  # stx-allow: STX-IO006
    except ValueError:
        row["stdout"] = p.stdout[-4_000:]
    row["stderr"] = p.stderr[-2_000:]
    return row


def _claims() -> list[dict]:
    import scitex_clew as clew

    out = []
    for c in clew.list_claims(limit=100_000, include_superseded=True):
        out.append({k: v for k, v in vars(c).items() if not k.startswith("_")})
    return out


def _runs() -> list[dict]:
    import scitex_clew as clew

    out = []
    for r in clew.list_runs(limit=100_000):
        r = dict(r) if isinstance(r, dict) else dict(vars(r))
        if isinstance(r.get("metadata"), str):
            try:
                r["metadata"] = json.loads(r["metadata"])  # stx-allow: STX-IO006
            except ValueError:
                pass
        out.append(r)
    return out


def _sha(path: str) -> str | None:
    import hashlib

    if not Path(path).is_file():
        return None
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


_STATE_KEYS = ("claim_value", "value", "source_file", "source_session", "source_hash", "source_keys")  # fmt: skip


def _state(c: dict) -> dict:
    return {k: c.get(k) for k in _STATE_KEYS}


def _claim_state() -> dict:
    return {c["claim_id"]: _state(c) for c in _claims()}


def _active(claims: list[dict]) -> list[dict]:
    return [c for c in claims if (c.get("status") or "") != "superseded"]


def inventory(out: str) -> None:
    claims = _claims()
    slices = {c["claim_id"]: _clew(["slice", c["claim_id"], "--level", "1"]) for c in _active(claims)}  # fmt: skip
    _dump(out, {"python": sys.executable, "claims": claims, "runs": _runs(),
                "slices": slices, "verify_strict": _clew(["verify", "--strict"]),
                "verify_default": _clew(["verify"])})  # fmt: skip


def _reregister(orig: dict, fields: dict | None = None) -> dict:
    """Register ``orig``'s claim again (same id) with ``fields`` changed,
    keeping every other field of the original registration."""
    import scitex_clew as clew

    keys = orig.get("source_keys")
    if isinstance(keys, dict):  # stored {".": {"pointer": p}} -> registered {".": p}
        keys = {k: (v.get("pointer") if isinstance(v, dict) and set(v) == {"pointer"} else v) for k, v in keys.items()}  # fmt: skip
    kw = {"file_path": orig["file_path"], "claim_type": orig["claim_type"],
          "line_number": orig.get("line_number"), "claim_value": orig.get("claim_value"),
          "source_file": orig.get("source_file"), "source_session": orig.get("source_session"),
          "claim_id": orig["claim_id"], "value": orig.get("value"), "source_keys": keys,
          "tolerance": orig.get("tolerance")}  # fmt: skip
    kw.update(fields or {})
    clew.remove_claim(orig["claim_id"])
    clew.add_claim(**{k: v for k, v in kw.items() if v is not None})
    return kw


def _rebind(spec: dict) -> dict:
    """Re-register ``spec["claim_id"]`` with ``spec["fields"]`` changed."""
    orig = spec.get("orig") or next(c for c in _claims() if c["claim_id"] == spec["claim_id"])
    return {"before": orig, "kwargs": _reregister(orig, spec.get("fields"))}


def _restore_claims(before: list[dict]) -> list[str]:
    """Undo claim registrations a twin run made or changed."""
    import scitex_clew as clew

    was = {c["claim_id"]: c for c in before}
    state0 = {c["claim_id"]: _state(c) for c in before}
    done = []
    for c in _claims():
        cid = c["claim_id"]
        if state0.get(cid) == _state(c):
            continue
        if cid in was:
            _reregister(was[cid])
        else:
            clew.remove_claim(cid)
        done.append(cid)
    return done


def _run(argv: list[str], cwd: str | None) -> dict:
    before = {r["session_id"] for r in _runs()}
    p = subprocess.run([sys.executable, *argv], cwd=cwd or PROJECT,
                       capture_output=True, text=True, timeout=1_800)  # fmt: skip
    new = sorted({r["session_id"] for r in _runs()} - before)
    return {"rc": p.returncode, "new_sessions": new, "tail": (p.stdout + p.stderr)[-2_500:]}  # fmt: skip


class PlantError(RuntimeError):
    """The plant could not be made as specified (the copy is not scored)."""


def _mutate(spec: dict) -> dict:
    """Change (``data`` / ``code``) or delete one file, at its container path."""
    from _plantlib import mutate_code, mutate_data

    p = Path(spec["path"])
    before = p.read_bytes()
    if spec["mode"] == "delete":
        p.unlink()
        return {"path": str(p), "bytes_before": len(before)}
    new = mutate_code(before, p.suffix) if spec["mode"] == "code" else mutate_data(before)  # fmt: skip
    if new == before:
        raise PlantError(f"mutation left {p} unchanged")
    p.write_bytes(new)
    return {"path": str(p), "bytes_before": len(before), "bytes_after": len(new)}


def _touch(spec: dict) -> dict:
    """Benign control: bump the mtime of files without changing a byte."""
    import os
    import time

    done = []
    for path in spec["paths"]:
        if os.path.isfile(path):
            t = time.time() + 3_600
            os.utime(path, (t, t))
            done.append(path)
    return {"touched": done}


def _links() -> dict[str, str]:
    """Every symlink in the project (path -> target), ``.git`` excluded."""
    import os

    out = {}
    for d, dirs, files in os.walk(PROJECT):
        dirs[:] = [x for x in dirs if x != ".git"]
        for n in [*files, *dirs]:
            p = os.path.join(d, n)
            if os.path.islink(p):
                out[p] = os.readlink(p)
    return out


def _restore_links(before: dict[str, str]) -> list[str]:
    """Undo symlinks a twin run made or re-pointed (e.g. ``symlink_from_cwd``)."""
    import os

    done = []
    for p, t in _links().items():
        if before.get(p) != t:
            os.unlink(p)
            if p in before:
                os.symlink(before[p], p)
            done.append(p)
    return done


def _twin(spec: dict) -> dict:
    """Write the broken twin next to the original script, run it the way the
    original ran, then bind the claim to the twin's matching output."""
    from _plantlib import twin_output, twin_source

    guard = {p: _sha(p) for p in spec.get("guard_files") or []}
    claims_before = _claims()
    claims0 = _claim_state()
    Path(spec["twin"]).write_text(twin_source(Path(spec["script"]).read_text()))
    links0 = _links()
    run = _run(spec["argv"], spec.get("cwd"))
    run["links_restored"] = _restore_links(links0)
    run["claims_restored"] = _restore_claims(claims_before)
    if run["rc"] != 0 or len(run["new_sessions"]) != 1:
        raise PlantError(f"twin run rc={run['rc']} sessions={run['new_sessions']}: {run['tail'][-600:]}")  # fmt: skip
    touched = sorted(p for p, h in guard.items() if _sha(p) != h)
    if touched:  # one fault per copy: the twin must not change recorded files
        raise PlantError(f"twin changed recorded files: {touched[:10]}")
    if _claim_state() != claims0:
        raise PlantError("claim registrations differ after restoring them")
    sid = run["new_sessions"][0]
    rec = _clew(["verify", sid])
    outs = [f["path"] for f in (rec.get("json") or {}).get("files") or [] if f.get("role") == "output"]  # fmt: skip
    shared = sorted(set(run["links_restored"]) & {f["path"] for f in (rec.get("json") or {}).get("files") or []})  # fmt: skip
    if shared:  # restoring the original's link would make the twin's own lineage stale: a second fault
        raise PlantError(f"twin recorded files through cwd links it shares with the original: {shared[:5]}")
    dest = twin_output(spec["source"], spec["script"], outs)
    if dest is None:
        raise PlantError(f"no twin output matches {spec['source']} among {outs[:20]}")
    if _sha(dest) == _sha(spec["source"]):
        raise PlantError(
            "the twin's output is byte-identical to the original: not a broken twin"
        )
    orig = next(c for c in claims_before if c["claim_id"] == spec["claim_id"])
    reb = _rebind({"orig": orig, "fields": {"source_file": dest, "source_session": sid}})  # fmt: skip
    keys = reb["before"].get("source_keys")
    differs = None
    if dest.endswith(".json") and isinstance(keys, dict) and set(keys) == {"."}:
        ptr = keys["."].get("pointer") if isinstance(keys["."], dict) else keys["."]
        a, b = _pointer(spec["source"], ptr), _pointer(dest, ptr)
        differs = None if a is _MISSING or b is _MISSING else a != b
    return {"twin_session": sid, "twin_output": dest, "twin_outputs": outs, "run": run,
            "located_value_differs": differs, **reb}  # fmt: skip


_MISSING = object()


def _pointer(path: str, ptr: str):
    """RFC 6901 JSON pointer into a JSON file (ground truth for the twin
    plant; independent of Clew's own locator code)."""
    try:
        node = _load(path)
        for part in [
            p.replace("~1", "/").replace("~0", "~") for p in ptr.split("/")[1:]
        ]:
            node = node[int(part)] if isinstance(node, list) else node[part]
        return node
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return _MISSING


#: A plain (non-session) process writing a result with raw file I/O.
_RAW_WRITE = (
    "import sys\n"
    "data = open(sys.argv[1], 'rb').read()\n"
    "sys.path.insert(0, '/e3bin')\n"
    "from _plantlib import raw_bytes\n"
    "open(sys.argv[2], 'wb').write(raw_bytes(data))\n"
)


def _raw(spec: dict) -> dict:
    run = _run(["-c", _RAW_WRITE, spec["source"], spec["dest"]], PROJECT)
    if run["rc"] != 0:
        raise PlantError(f"raw write rc={run['rc']}: {run['tail'][-600:]}")
    reb = _rebind({"claim_id": spec["claim_id"], "fields": {"source_file": spec["dest"], "source_session": None}})  # fmt: skip
    return {"run": run, **reb}


def plant(spec_path: str, out: str) -> None:
    spec = _load(spec_path)
    res = []
    for op in spec["ops"]:
        try:
            ops = {"mutate": _mutate, "touch": _touch, "rebind": _rebind, "twin": _twin, "raw": _raw}  # fmt: skip
            r = ops[op["op"]](op)
            res.append({"op": op["op"], "ok": True, **r})
        except Exception as exc:  # stx-allow: fallback (reason: recorded; the copy is marked plant-failed, never scored)
            res.append({"op": op["op"], "ok": False, "error": f"{type(exc).__name__}: {exc}"[:1_500]})  # fmt: skip
            break
    _dump(out, {"ops": res, "claims": _claims()})


def verify(out: str) -> None:
    """The verdict (``verify --strict``) and the per-claim material the
    localisation rule reads: ``clew chain`` of the claim's source over the
    full recorded chain and over the level-1 slice (``--minimal``)."""
    claims = _active(_claims())
    per = {}
    for c in claims:
        src = c.get("source_file")
        per[c["claim_id"]] = {
            "source_file": src,
            "chain": _clew(["chain", src]) if src else None,
            "chain_slice": _clew(["chain", src, "--minimal"]) if src else None,
        }
    _dump(out, {"verify_strict": _clew(["verify", "--strict"]),
                "verify_default": _clew(["verify"]),
                "verify_strict_text": _clew(["verify", "--strict"], json_out=False),
                "dag_strict": _clew(["dag", "--claims", "--strict"]),
                "claims": per})  # fmt: skip


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "plant":
        plant(sys.argv[2], sys.argv[3])
    else:
        {"inventory": inventory, "verify": verify}[cmd](sys.argv[2])
