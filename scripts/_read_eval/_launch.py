"""SAC launch ADAPTER for E4 reader units: spec emission and live launch.

For every (reader x item x condition) unit of a design this writes the SAC
agent spec a launch would use, rendered from the SAME shared base spec as
the solver pilot (``scripts/_sac_runner/specs/solver.base.yaml`` through
``_sac_runner._spec.render_spec``) with a small, declared reader patch
(:data:`READER_PATCH`), plus a ``unit.json`` (what to stage, where, and the
SAC capabilities the launch needs). Nothing here starts a container,
calls ``sac``, reads a key, or touches a store. Live launch is gated on
the capabilities and qualification in :data:`SAC_REQUIREMENTS`.
:func:`launch` runs chosen units LIVE through
the solver driver (``_sac_runner._driver.run``): arm A0, the packet as the
project, the reader prompt, :data:`READER_PATCH` and the reader name prefix,
no manipulation check. Nothing else differs from a solver run.

A reader is A0-shaped: no skills, no hooks, the neutral home AGENTS.md;
its only input is the packet (staged as the agent's git worktree, exactly
like ``_sac_runner._driver.stage_project``) and the prompt (QUESTION.md +
the reader finish protocol). Its store is an EMPTY per-unit database: a
reader has no records to query in either condition, and without a DSN
clew would fall back to the fleet store.
"""

from __future__ import annotations

from pathlib import Path

from scripts._runner._files import dump_yaml, read_json, read_yaml, write_json
from scripts._runner._layout import IMAGE_MANIFEST
from scripts._sac_runner import _layout as SL
from scripts._sac_runner._driver import container_dsn
from scripts._sac_runner._spec import (
    BASE_SPEC,
    PLACEHOLDERS,
    fill_patch,
    patch_spec,
    render_spec,
    write_spec,
)

from ._question import QUESTION, REVIEW_TOOLS

SAC_CARD = "sac-solver-launch-requirements-from-pscl-20261118"
FINISH = Path(__file__).resolve().parent / "reader_text" / "finish_protocol.txt"
NAME_PREFIX = "pscl-reader-"
READER_SAC_VERSION = "0.42.0"
#: Placeholder values only a live launch can know (the SAC venv's base Python).
AT_LAUNCH = {"SAC_PYTHON_ROOT": "<resolved at launch: _sac_runner._driver.sac_prefixes()>"}  # fmt: skip
#: The only differences from the solver base spec (dotted path -> value).
READER_PATCH = {
    "metadata.labels.role": "reader",
    "metadata.labels.description": "reader run (one review task)",
    # A reader may run the image's `clew` (both conditions alike). Without a
    # scope override clew MINTS a project id into <packet>/.scitex/clew/ on
    # first use, i.e. writes into the material under review (live pilot
    # 2026-11-19: 2 of 4 slice readers). An explicit scope makes clew write
    # nothing there (scitex_clew._db._scope: the override wins and the id
    # file is never written); the per-unit store is empty either way.
    "spec.apptainer.env+": {"SCITEX_CLEW_PROJECT": "review"},
}
#: The Clew condition's review tools: scitex-live-paper's own MCP server from
#: the IMAGE's agent venv (stdio, a child of Hermes inside the sealed run, so
#: no egress), restricted to the two review tools (Hermes ``tools.include``;
#: no resources/prompts utilities). Its cwd is the packet, so the report path
#: in REVIEW.md resolves. Every call lands in SAC's ``outcome.json``
#: ``tool_calls`` as ``mcp__live_paper__<tool>`` with its arguments and
#: result size. Only the Clew condition gets it (its material IS the review).
CLEW_MCP = {
    "live-paper": {
        "type": "stdio",
        "command": "/opt/venv-agent/bin/scitex-live-paper",
        "args": ["mcp", "start"],
        "cwd": "{{ WORKDIR }}",
        # The review server reads the report file and needs no store.
        # SAC 0.42.0 excludes inherited env and generated PG credentials.
        "inherit_env": False,
        # SAC hands Hermes only servers marked alwaysLoad (or selected by a
        # server:<name> channel; a sealed reader has none).
        "alwaysLoad": True,
        "tools": {"include": list(REVIEW_TOOLS), "resources": False, "prompts": False},
    }
}  # fmt: skip
DEFAULT_BUDGET_S = 1_800


def blocking_for(condition: str) -> list[str]:
    """Unmet blocking SAC requirements that apply to units of ``condition``
    (a requirement without a ``condition`` applies to every unit)."""
    return [r["id"] for r in SAC_REQUIREMENTS if r["blocking"] and r.get("condition", condition) == condition]  # fmt: skip


def ro_binds(packet: Path) -> list[str]:
    """Every top-level entry of the packet bound READ-ONLY over itself in the
    agent's worktree (apptainer applies these after the rw repo bind, so the
    nested ``:ro`` wins). The worktree directory itself stays writable: the
    reader's ``ANSWER.json`` and ``DONE`` are new files there. Checked live
    (2026-11-19): write, append, rm and mv of a bound file fail; new files in
    the worktree succeed."""
    if not packet.is_dir():
        raise FileNotFoundError(f"packet missing: {packet}")
    return [f"{{{{ WORKDIR }}}}/{p.name}:{{{{ WORKDIR }}}}/{p.name}:ro" for p in sorted(packet.iterdir())]  # fmt: skip


def reader_patch(condition: str, packet: Path) -> dict:
    """The declared spec patch of one unit: :data:`READER_PATCH`, the packet
    bound read-only, and in the Clew condition the review tools."""
    patch = {**READER_PATCH, "spec.apptainer.binds+": ro_binds(packet)}
    if condition == "slice":
        patch["spec.mcp_servers+"] = CLEW_MCP
    return patch


#: What SAC must provide before any E4 unit may be launched.
SAC_REQUIREMENTS = (
    {"id": "egress_allowlist", "blocking": False, "sac_v0_39_3": "missing (host network)",
     "sac_v0_40_0": "provided: spec.sandbox.egress (model endpoint + package index; blocked/allowed jsonl per run)",
     "need": "container egress limited to the model endpoint (opencode.ai) and the private store pin; nothing else",
     "why": "E4 packets hold benchmark-derived project material (replayed agent projects); the pilot's host network was acceptable only for the toy project"},
    {"id": "per_run_reset", "blocking": False, "sac_v0_39_3": "partial (fresh session + per-run name/home; deletion done by our driver)",
     "sac_v0_40_0": "provided: spec.sandbox.run (fresh overlay, $HOME, /tmp, /uvwork per run)",
     "need": "every unit starts from a provably empty Hermes home and memory (no session, memory, skill or cache carried from any earlier unit), asserted by SAC",
     "why": "the crossover gives each reader both conditions; a reader that remembers an earlier item or packet breaks the within-item contrast"},
    {"id": "outcome_capture", "blocking": False, "sac_v0_39_3": "partial (driver reads Hermes state.db; t_done polled every 5 s)",
     "sac_v0_40_0": "provided: outcome.json start/end, exit status, token totals, files written, tool_calls + files_read (paths, offsets, result bytes) and first assistant-message time from the Hermes transcript (source='harness transcript')",
     "need": "per run: start / first-token / end timestamps, harness exit code, token totals (input, output, cache read, reasoning), and a tool-call log naming each file opened and bytes read",
     "why": "time-to-answer and tokens/bytes read are E4 measures (_outcome.FIELDS); files_opened / bytes_read are unavailable without the tool-call log"},
    {"id": "readonly_packet", "blocking": False, "sac_v0_39_3": "missing (worktree bound rw)",
     "sac_v0_40_1": "provided through the spec's own binds: every top-level packet entry bound ':ro' over itself after the rw repo bind (ro_binds); the worktree dir stays writable for ANSWER.json/DONE",
     "need": "the packet bound read-only with one writable answer location",
     "why": "a reader must not alter its material; the manifest diff after the run still flags any change or extra file (packet_modified)"},
    {"id": "review_tools", "blocking": False, "condition": "slice",
     "sac_v0_40_1": ("missing: SAC bakes the spec env (SCITEX_STORE_DSN) into every stdio MCP entry and re-fills it "
                     "from the launch env even when the entry declares it; the Hermes profile check then refuses any "
                     "entry with a PostgreSQL DSN unless it carries PGUSER + PGPASSFILE backed by a host .pgpass row "
                     "for that role (PgIdentityCredentialError, live pilot 3 probe; nothing launched). A store-free "
                     "MCP server cannot be declared in a sealed spec."),
     "sac_v0_42_0": "qualified: store-free live Hermes reader completed both tools in synthetic probe r8239ff506738",
     "need": "a sealed spec can declare a stdio MCP server that receives NO store DSN (an opt-out of the spec-env bake per entry, or an explicit env allowlist per entry)",
     "why": "the Clew condition's review is served by scitex-live-paper's MCP tools so that per-claim requests become logged tool calls (effort allocation per claim)"},
    {"id": "model_pin", "blocking": False, "sac_v0_39_3": "engine named in spec; served model version not recorded",
     "need": "the served model id/version and sampling parameters recorded per run",
     "why": "reader identity must be reportable and frozen at T"},
)  # fmt: skip


def prompt() -> str:
    return QUESTION.rstrip() + "\n\n" + FINISH.read_text().strip()


def unit_values(unit: dict, image: str, budget_s: int, runs_root: Path) -> dict:
    root = runs_root / unit["unit_id"]
    repo = root / "project"
    db = f"rd_{unit['unit_id']}"
    return {"REPO": str(repo), "WORKDIR": str(repo / ".worktrees" / "task"), "PG_DIR": str(root / "pg"),
            "MODEL_KEY": SL.model_key_for(unit["unit_id"]), "SANDBOX_ROOT": str(SL.SANDBOX_ROOT),
            "SAC_PREFIX": str(SL.SAC_VENV),
            **AT_LAUNCH, "STORE_DSN": container_dsn(db, db), "IMAGE": image, "PROMPT": prompt(),
            "BUDGET_S": str(budget_s)}  # fmt: skip


def emit(materials: Path, design: dict, out: Path, budget_s: int = DEFAULT_BUDGET_S,
         image_manifest: Path = IMAGE_MANIFEST, runs_root: Path | None = None) -> dict:  # fmt: skip
    """Write ``out/<unit_id>/{spec.yaml,unit.json}`` for every unit and
    ``out/launch_plan.json``; return the plan. Launches nothing."""
    img = read_json(image_manifest)
    runs_root = runs_root or SL.ROOT / "reader-runs"
    units = design["units"]
    for u in units:
        vals = unit_values(u, img["image_path"], budget_s, runs_root)
        assert set(vals) == set(PLACEHOLDERS)
        d = out / u["unit_id"]
        packet = materials / "items" / u["item_id"] / u["condition"]
        patch = fill_patch(reader_patch(u["condition"], packet), vals)
        doc = patch_spec(write_spec(d / "spec.yaml", render_spec(vals)), patch)
        (d / "spec.yaml").write_text(dump_yaml(doc))
        write_json(d / "unit.json", {
            "unit": u, "agent_name": NAME_PREFIX + u["unit_id"], "arm": "A0 (no skills, no hooks)",
            "packet": str(packet), "spec_patch": sorted(patch),
            "stage": {"repo": vals["REPO"], "worktree": vals["WORKDIR"], "how": "_sac_runner._driver.stage_project(packet, None, repo)"},
            "store": {"db": f"rd_{u['unit_id']}", "contents": "empty (created at launch, dropped after)"},
            "resolve_at_launch": sorted(AT_LAUNCH), "launched": False,
            "requires": blocking_for(u["condition"])})  # fmt: skip
    blocking = [r["id"] for r in SAC_REQUIREMENTS if r["blocking"]]
    status = (
        f"BLOCKED: reader launch requirements awaiting qualification: {blocking}"
        if blocking
        else f"NOT LAUNCHED: specs emitted for SAC {READER_SAC_VERSION}"
    )
    plan = {"launched": False, "status": status,
            "sac_card": SAC_CARD, "sac_version_spec_format": READER_SAC_VERSION,
            "base_spec": str(BASE_SPEC.relative_to(BASE_SPEC.parents[3])), "reader_patch": READER_PATCH, "clew_mcp": CLEW_MCP,
            "image": img["image_path"], "image_sha256": img.get("image_sha256"), "budget_s": budget_s,
            "units": len(units), "requirements": list(SAC_REQUIREMENTS)}  # fmt: skip
    write_json(out / "launch_plan.json", plan)
    return plan


def load_spec(path: Path) -> dict:
    return read_yaml(path)


def launch(materials: Path, design: dict, unit_ids: list[str], runs: Path,
           budget_s: int = DEFAULT_BUDGET_S, jobs: int = 1) -> list[dict]:  # fmt: skip
    """Run the named units LIVE through SAC (at most 2 at once).

    ``runs/<unit_id>/`` gets the ``_sac_runner`` layout that
    ``_outcome.from_sac_run`` scores, plus ``unit.json``. A failed unit is
    recorded in ``runs/launch.json`` and the others go on; ``score`` counts a
    unit without a finished run as invalid, never dropped.
    """
    from concurrent.futures import ThreadPoolExecutor

    from scripts._sac_runner._driver import run

    by_id = {u["unit_id"]: u for u in design["units"]}
    missing = [u for u in unit_ids if u not in by_id]
    if missing:
        raise KeyError(f"units not in the design: {missing}")

    def one(uid: str) -> dict:
        u = by_id[uid]
        packet = materials / "items" / u["item_id"] / u["condition"]
        out = runs / uid
        row = {"unit_id": uid}
        blocked = blocking_for(u["condition"])
        if blocked:  # refused before anything is staged or started
            row["error"] = (
                f"BLOCKED: {blocked} awaiting qualification for the {u['condition']} condition"
            )
            return row
        try:
            res = run("A0", packet, None, out, budget_s=budget_s, check=False, prompt=prompt(),
                      spec_patch=reader_patch(u["condition"], packet), name_prefix=NAME_PREFIX,
                      sac_version=READER_SAC_VERSION)  # fmt: skip
            row.update(completion=res.get("completion"), wall_s=res.get("wall_s"))
        except Exception as exc:  # stx-allow: fallback (reason: one unit's failure is recorded in launch.json and scored as invalid, never hidden)
            row["error"] = f"{type(exc).__name__}: {exc}"
        out.mkdir(parents=True, exist_ok=True)
        write_json(out / "unit.json", {"unit": u, "packet": str(packet)})
        return row

    runs.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max(1, min(jobs, 2))) as pool:
        rows = list(pool.map(one, unit_ids))
    write_json(runs / "launch.json", {"units": rows, "budget_s": budget_s})
    return rows
