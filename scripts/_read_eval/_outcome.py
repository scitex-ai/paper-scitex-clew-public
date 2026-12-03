"""One reader unit's OUTCOME record: the fields E4 scores and analyses.

The fields are fixed now, before any live run. A SAC run (``scripts/
_sac_runner`` result layout: ``result.json`` + the collected ``workdir/``)
is mapped by :func:`from_sac_run`; the dry-run readers write the same
record directly. A field SAC v0.39.3 cannot provide is ``None`` and named
in ``unavailable`` — never guessed.

=====================  ======================================================
field                  source (SAC run)
=====================  ======================================================
unit_id .. condition   the design (``_design.assign``)
launcher               ``sac`` | ``dryrun:<reader>``
answer_text            ``workdir/ANSWER.json`` (the reader's answer file)
completion             ``result.json: completion.reason`` (done | budget)
wall_s                 ``result.json: agent_wall_s`` (start -> stop)
t_answer_s             ``result.json: completion.t_done_s`` (start -> DONE;
                       driver polls every 5 s)
tokens_input/output    ``result.json: hermes_usage.token_totals``
tokens_cache_read      (Hermes ``state.db``; SAC does not emit them)
tokens_reasoning
packet_modified        packet files changed/added/removed by the reader
                       other than ANSWER.json / DONE
                       (``workdir_manifest.json: diff``)
files_opened           packet-relative paths the reader opened with Hermes'
                       file tools (``read_file``/``search_files``/
                       ``view_file``), sorted unique, from SAC 0.40.0
                       ``outcome.json: files.read`` (``result.json:
                       sac_outcome``; source = the HARNESS TRANSCRIPT, not a
                       syscall trace: what a shell command reads is not in it)
bytes_read             sum of those tools' result sizes (bytes the reader
                       received through them)
tool_call_counts       ``outcome.json: tool_calls.tool_call_counts`` (every
                       tool, incl. shell commands)
synthetic              True for dry-run readers (times/tokens are not measured)
=====================  ======================================================
"""

from __future__ import annotations

from pathlib import Path

from scripts._runner._files import read_json

from ._question import ANSWER_FILE

FIELDS = ("unit_id", "reader_id", "item_id", "condition", "launcher", "answer_text",
          "completion", "wall_s", "t_answer_s", "tokens_input", "tokens_output",
          "tokens_cache_read", "tokens_reasoning", "packet_modified", "files_opened",
          "bytes_read", "tool_call_counts", "synthetic", "unavailable")  # fmt: skip
#: Reader-written files that are not a modification of the packet.
READER_FILES = {ANSWER_FILE, "DONE"}
_TOKENS = {"tokens_input": "input_tokens", "tokens_output": "output_tokens",
           "tokens_cache_read": "cache_read_tokens", "tokens_reasoning": "reasoning_tokens"}  # fmt: skip


def record(unit: dict, **fields) -> dict:
    """A complete outcome record (every field present; unknown keys refused)."""
    bad = set(fields) - set(FIELDS)
    if bad:
        raise KeyError(f"not outcome fields: {sorted(bad)}")
    out = {k: None for k in FIELDS}
    out.update({k: unit[k] for k in ("unit_id", "reader_id", "item_id", "condition")})
    out.update(fields)
    out["unavailable"] = sorted(
        k for k in ("files_opened", "bytes_read") if out[k] is None
    )
    return out


def _modified(diff) -> list[str]:
    """Paths the reader changed, from the driver's manifest diff
    (``scripts._runner._files.manifest_diff``: added / deleted / modified)."""
    paths = [p for k in ("added", "deleted", "modified") for p in (diff or {}).get(k) or []]  # fmt: skip
    return sorted(p for p in paths if Path(p).name not in READER_FILES)


def packet_path(path: str | None, workdir: str | None) -> str | None:
    """A path the reader passed to a tool, relative to its packet (the
    agent's cwd ``workdir``); a path outside the packet stays absolute."""
    if not path:
        return None
    p = Path(path)
    if not p.is_absolute():
        return str(Path(*[x for x in p.parts if x != "."])) if p.parts else "."
    if workdir and (p == Path(workdir) or Path(workdir) in p.parents):
        return str(p.relative_to(workdir)) or "."
    return str(p)


def file_reads(res: dict) -> tuple[list[str] | None, int | None, dict | None]:
    """(files_opened, bytes_read, tool_call_counts) from SAC's outcome
    record in ``result.json``; ``None`` where SAC recorded no transcript."""
    sac = res.get("sac_outcome") or {}
    tc = sac.get("tool_calls") or {}
    reads = (sac.get("files") or {}).get("read")
    if reads is None:
        return None, None, tc.get("tool_call_counts")
    wd = res.get("agent_workdir")
    opened = sorted({q for r in reads if (q := packet_path(r.get("path"), wd))})
    return opened, sum(r.get("result_bytes") or 0 for r in reads), tc.get("tool_call_counts")  # fmt: skip


def from_sac_run(unit: dict, run_dir: Path) -> dict:
    """The outcome of one unit from a finished ``_sac_runner``-layout run dir."""
    res = read_json(run_dir / "result.json")
    opened, nbytes, counts = file_reads(res)
    ans = run_dir / "workdir" / ANSWER_FILE
    totals = (res.get("hermes_usage") or {}).get("token_totals") or {}
    man = run_dir / "workdir_manifest.json"
    return record(unit, launcher="sac",
                  answer_text=ans.read_text() if ans.is_file() else None,
                  completion=(res.get("completion") or {}).get("reason"),
                  wall_s=res.get("agent_wall_s"),
                  t_answer_s=(res.get("completion") or {}).get("t_done_s"),
                  **{k: totals.get(v) for k, v in _TOKENS.items()},
                  packet_modified=_modified(read_json(man).get("diff")) if man.is_file() else None,
                  files_opened=opened, bytes_read=nbytes, tool_call_counts=counts,
                  synthetic=False)  # fmt: skip
