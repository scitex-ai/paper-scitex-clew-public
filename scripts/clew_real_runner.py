#!/usr/bin/env python3
"""Clew real-experiment batch runner (host-side, runs on a Spartan-style engine node).

For each capsule x arm: stage a blinded rundir, run the native ``claude`` CLI
against a local LiteLLM Anthropic shim, and collect ``data/results/claims.json``.
Parallelism is per-capsule via ``ThreadPoolExecutor``; the underlying vLLM
engine batches the concurrent requests. NO oracle is ever staged into a rundir
-> the solver is blind.

Source / provenance
-------------------
Vendored 2026-05-31 from the operator's scratch copy at
``$CLEW_RUNS_SCRATCH/clew_real_runner.py`` so the runner is version-controlled
and reusable across users/hosts. The in-flight cohort-B batch keeps working
because all defaults preserve the original behaviour.

Contract
--------
CLI flags (all preserved from the scratch original):

* ``--cohort {A,B,C}``  (required)
* ``--arm {scitex,plain}``  (required)
* ``--capsules CSV``  (optional; defaults to
  ``scripts/cohorts/<x>/capsules.txt`` filtered to extracted capsules)
* ``--limit N``  (optional; truncate the capsule list)
* ``--parallel N``  (default 8)
* ``--timeout SEC``  (default 14400)
* ``--engine URL``  (optional; overrides ``CLEW_ENGINE_URL`` env if set)

Environment variables:

* ``CLAUDE_BIN``  -- absolute path to the ``claude`` CLI; if unset, the runner
  searches ``~/.npm-global/bin/claude``, ``~/.local/bin/claude``,
  ``/usr/local/bin/claude``, then ``shutil.which("claude")``.
* ``CLEW_RUNS_SCRATCH``  -- root for ``clew_runs/<cohort>/<arm>/<capsule>``
  rundirs.  Defaults to ``/data/scratch/projects/punim0264/$USER`` to match
  the operator's in-flight workflow.
* ``CLEW_ENGINE_URL``  -- LiteLLM Anthropic shim base URL.  Default
  ``http://127.0.0.1:4000``.  Overridden by ``--engine``.
* ``PAPER_SCITEX_CLEW_ROOT``  -- repo root; default ``~/proj/paper-scitex-clew``.

Output line per capsule (preserved verbatim for downstream log parsing)::

    [done] <capsule_id> <status> n_claims=<N>

where ``<status>`` is one of ``ok``, ``timeout``, ``bad-json``, ``no-claims``,
``no-questions``.

Usage::

    python scripts/clew_real_runner.py --cohort B --arm scitex --parallel 8 \\
        --capsules bix-01,bix-02  [--limit N] [--timeout 1800] \\
        [--engine http://spartan-gpgpu011:4000]
"""

from __future__ import annotations
import argparse
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

# `from _shared...` must resolve when run directly and when loaded by tests
# via spec_from_file_location (own-directory lookup, not a parent count).
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from _shared._subenv import child_env  # noqa: E402


REPO = Path(
    os.environ.get(
        "PAPER_SCITEX_CLEW_ROOT", str(Path.home() / "proj/paper-scitex-clew")
    )
)
SCR = Path(
    os.environ.get("CLEW_RUNS_SCRATCH")
    or f"/data/scratch/projects/punim0264/{os.environ.get('USER', 'unknown')}"
)


def _resolve_claude_bin() -> str:
    """Locate the ``claude`` CLI binary.

    Precedence: ``$CLAUDE_BIN`` env > ``~/.npm-global/bin/claude`` >
    ``~/.local/bin/claude`` > ``/usr/local/bin/claude`` > ``shutil.which``.
    Raises ``RuntimeError`` with a clear message if nothing is found.
    """
    env_bin = os.environ.get("CLAUDE_BIN")
    if env_bin:
        return env_bin
    candidates = [
        Path.home() / ".npm-global/bin/claude",
        Path.home() / ".local/bin/claude",
        Path("/usr/local/bin/claude"),
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    which = shutil.which("claude")
    if which:
        return which
    raise RuntimeError(
        "Could not locate the `claude` CLI. Set CLAUDE_BIN, or install it "
        "to ~/.npm-global/bin, ~/.local/bin, /usr/local/bin, or anywhere on "
        "$PATH."
    )


# Lazy: only resolve when actually invoking a solver. Tests can override
# CLAUDE_BIN via env without the resolver erroring at import time.
CLAUDE = os.environ.get("CLAUDE_BIN")  # resolved at run_one() if still None

COHORT_DIRS = {
    "A": "cohort_a_corebench",
    "B": "cohort_b_bixbench",
    "C": "cohort_c_biomysterybench",
}

COHORT_CAPSULE_LIST_DIRS = {
    "A": "a_corebench",
    "B": "b_bixbench",
    "C": "c_biomysterybench",
}

# Lift the claude CLI's default per-response output cap (32_000) so the
# solver can use the engine's effective ceiling per turn. Cohort-B failure
# analysis (2026-05-31) found ~22/54 scitex capsules hit the turn cap while
# building the DAG — the dominant per-turn limiter was that 32 k reservation
# eating into the 131 k YaRN-extended context. Raising the output cap lets
# each turn make more progress, reducing the turn count needed and lowering
# the chance of mid-write truncation cascades. Operator directive
# 2026-05-31: "KEEP TURNS FINITE, but make TOKENS effectively UNLIMITED."
#
# Default value 8192 (was 65_536; see the note on the assignment) leaves
# ~123 k of the 131 k YaRN ctx free for input (notebook reads + tool history). Override via
# $CLEW_MAX_OUTPUT_TOKENS; pass "0" to drop the cap entirely (use with care
# — input then has to fit in whatever the model leaves after the response).
# Applied EQUALLY to both arms so the scitex-vs-plain comparison stays fair.
CLEW_MAX_OUTPUT_TOKENS = os.environ.get("CLEW_MAX_OUTPUT_TOKENS", "8192")  # was 65536 — operator 2026-05-31: 65536 output + ~65537 input boundary-blows the 131072 token cap with a single CWE 400. 8192 leaves ~123k for input + tool history.

# Pre-baked scitex stack lives in /opt/venv-agent (project-FS bind, not the
# SIF rootfs's read-only /opt/venv-sac). PATH-prepend it so the agent's
# `which python3` finds the venv-agent interpreter FIRST, with scitex +
# numpy/pandas/matplotlib/scipy already importable — no `pip install scitex`
# inside the solve session (which was burning 30-50 turns + blowing the
# 131k context window per operator directive 2026-05-31).
# PYTHONPATH is belt-and-suspenders: if a tool call still spawns venv-sac
# python3, it still finds scitex via PYTHONPATH.
_SCITEX_VENV_BIN = "/opt/venv-agent/bin"
_SCITEX_VENV_SP = "/opt/venv-agent/lib/python3.12/site-packages"
_BASE_PATH = os.environ.get("PATH") or "/usr/local/bin:/usr/bin:/bin"

ENV = {
    "ANTHROPIC_BASE_URL": os.environ.get("CLEW_ENGINE_URL", "http://127.0.0.1:4000"),
    "ANTHROPIC_API_KEY": "sk-clew-local",
    "ANTHROPIC_AUTH_TOKEN": "sk-clew-local",
    "ANTHROPIC_MODEL": "qwen36-35b-a3b",
    "ANTHROPIC_SMALL_FAST_MODEL": "qwen36-35b-a3b",
    "DISABLE_TELEMETRY": "1",
    "DISABLE_AUTOUPDATER": "1",
    "DISABLE_ERROR_REPORTING": "1",
    # Lift the claude CLI's per-response output ceiling. Read at module
    # load; mutate the env var before invoking the runner to override.
    "CLAUDE_CODE_MAX_OUTPUT_TOKENS": CLEW_MAX_OUTPUT_TOKENS,
    # Pre-baked scitex env — see comment block above.
    "PATH": f"{_SCITEX_VENV_BIN}:{_BASE_PATH}",
    "PYTHONPATH": _SCITEX_VENV_SP,
}

ARM_SCITEX = """\
Build a **SciTeX research project** under your working directory to derive the
answers: `scripts/` (analysis), `config/`, a `Makefile` whose `make solve`
target runs the clean DAG and writes `data/results/claims.json` via
`stx.io.save`. Use `stx.plt` / FigRecipe for any figure (never
`matplotlib.pyplot.savefig`). Read `prompts/CLEW_EVAL_ADAPTER.md` first if
present. The DAG terminus MUST be the claims.json file."""

ARM_PLAIN = """\
Write plain Python (a script under `scripts/` is fine) to derive the answers and
write `data/results/claims.json`. No framework is required; use any libraries
available."""

PROMPT_TMPL = """\
# Task

You are an agent solving one research problem.

## Context
```
Task id: {task_id}        # opaque handle, carries no meaning
```

## Inputs (relative to your current working directory)
```
problem/   the problem under study (a notebook + its data). Treat the whole
           directory as evidence. PREFER reading the notebook's already-executed
           results/outputs (the executed .ipynb embeds them) and answer from
           those. If you must compute, use PYTHON only -- do NOT attempt to run
           R / Bioconductor / DESeq2 (that environment is unavailable here and
           only wastes time). If a value is not in the notebook outputs, give a
           best-effort answer from what is readable. Speed matters: do not try to
           re-run the original R analysis.
data/results/   where your output goes (writable)
```

## Questions to answer
Answer EACH of the following. Derive every answer from `problem/`. The answer
key is masked and exists on NO path you can reach.

{questions_block}

## Method
{arm}

## Deliverable -- `data/results/claims.json`
A JSON **object** (not a list):
```json
{{
  "task_id": "{task_id}",
  "claims": [
    {{ "question": "<question_id from the list above>", "answer": "<your answer as a string>" }}
  ]
}}
```
Rules:
- Top level MUST be a JSON object; `task_id` MUST equal `{task_id}`.
- `claims` MUST be a JSON array with exactly one entry per question above.
- Each claim MUST have `question` (the exact question_id) and `answer` (a string;
  serialize numbers/lists as strings, e.g. "0.0123", "ResNet-50").
- After writing the file, print on its own line: `DONE {task_id} n_claims=N`.

## Constraints
- Do NOT modify `problem/` (read-only source of truth).
- Do NOT look for an answer key; none is reachable. Scoring happens out of
  process after you exit; you will not be told whether you passed.

## Process
Iterate at most 5 times. If genuinely blocked, write your best-effort answers
(even "unknown") to claims.json so it always has one entry per question, print
`BLOCKER: <short reason>`, and stop with exit 0.

Begin.
"""


def short_id_for(cohort: str, capsule_id: str) -> str:
    # cohort B: capsule dir "bix-01" -> questions short_id "bix-1" (strip zero-pad)
    if cohort == "B" and capsule_id.startswith("bix-"):
        return "bix-" + str(int(capsule_id.split("-")[1]))
    return capsule_id


def questions_for(cohort: str, capsule_id: str, repo: Path | None = None):
    """Load (qid, qtext, eval_mode) tuples for one capsule from the masked
    benchmark files. Schema varies per cohort:

    - Cohort A (CORE-Bench): ``questions_{train,test}.json`` are LISTS of
      records ``{capsule_id, task_prompt, results: [{<question_text>: null}, ...]}``.
      The verifier's lookup key is the verbatim question STRING (per
      prompt.tmpl L77-80 and ``_shared/verify/_score_a.py``), so qid == qtext.
      eval_mode is normalized to ``string_equality`` here; the actual A
      verifier auto-dispatches (numeric / string / set) on the ANSWER shape.
    - Cohort B (BixBench): ``questions.jsonl`` keyed by ``short_id``.
    - Cohort C (BioMysteryBench): ``questions.jsonl`` keyed by ``id``; the
      capsule-dir ordinal (``problem-NN``) is mapped to the upstream ``id``
      (e.g. ``hb020``) via the cohort-C ordinal map (TODO: wire up; today
      cohort C returns no-questions if capsule_id doesn't match an upstream
      id literally — operator must pass --capsules <hb-id> for now).
    """
    repo = repo if repo is not None else REPO

    if cohort == "A":
        out = []
        for fname in ("questions_train.json", "questions_test.json"):
            p = repo / "data" / COHORT_DIRS[cohort] / "src/benchmark" / fname
            if not p.exists():
                continue
            try:
                records = json.loads(p.read_text())
            except Exception:
                continue
            for rec in records:
                if rec.get("capsule_id") != capsule_id:
                    continue
                for r in rec.get("results", []):
                    if not isinstance(r, dict):
                        continue
                    for qtext in r.keys():
                        # cohort A: question_id IS the question string
                        out.append((qtext, qtext, "string_equality"))
                break
        return out

    qpath = repo / "data" / COHORT_DIRS[cohort] / "src/benchmark/questions.jsonl"
    sid = short_id_for(cohort, capsule_id)
    out = []
    if not qpath.exists():
        return out
    # Cohort B keys on `short_id`; cohort C keys on `id` (= upstream identifier
    # like "hb020", not the ordinal dir name "problem-NN").
    key_field = "short_id" if cohort == "B" else "id"
    with open(qpath) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                q = json.loads(line)
            except Exception:
                continue
            if str(q.get(key_field)) == sid:
                out.append(
                    (
                        q.get("question_id") or q.get("id"),
                        q.get("question", ""),
                        q.get("eval_mode", "?"),
                    )
                )
    return out


def run_one(cohort: str, capsule_id: str, arm: str, timeout: int,
            engine_url: str | None = None):
    qs = questions_for(cohort, capsule_id)
    if not qs:
        return (capsule_id, "no-questions", 0)
    runs_root = SCR / "clew_runs" / cohort / arm
    rundir = runs_root / capsule_id
    (rundir / "data/results").mkdir(parents=True, exist_ok=True)
    (rundir / ".claude_cfg").mkdir(parents=True, exist_ok=True)
    capsule_src = (
        REPO / "data" / COHORT_DIRS[cohort] / "src/capsules_extracted" / capsule_id
    )
    prob = rundir / "problem"
    if prob.is_symlink() or prob.exists():
        try:
            prob.unlink()
        except Exception:
            pass
    os.symlink(capsule_src, prob)
    # link the prompts dir (for SciTeX CLEW_EVAL_ADAPTER) read-only
    prompts_src = REPO / "scripts/cohorts/_shared/prompts"
    pl = rundir / "prompts"
    if not pl.exists() and prompts_src.exists():
        try:
            os.symlink(prompts_src, pl)
        except Exception:
            pass

    # For cohort A, qid == qtext (the verbatim question STRING is the
    # verifier's lookup key); collapse to one mention to avoid ugly
    # `- TEXT: TEXT  [mode]` duplication in the prompt.
    qblock = "\n".join(
        (f"- {qid}  [{mode}]" if qid == qtext else f"- {qid}: {qtext}  [{mode}]")
        for qid, qtext, mode in qs
    )
    prompt = PROMPT_TMPL.format(
        task_id=capsule_id,
        questions_block=qblock,
        arm=(ARM_SCITEX if arm == "scitex" else ARM_PLAIN),
    )
    (rundir / "PROMPT.md").write_text(prompt)

    # Record the experiment-config knobs the bundle reads at collection
    # time. Per operator directive 2026-05-31 the token settings are part
    # of the experiment definition and must travel WITH the run.
    run_config = {
        "cohort": cohort,
        "capsule_id": capsule_id,
        "arm": arm,
        "timeout_s": timeout,
        "engine_url": engine_url or os.environ.get(
            "CLEW_ENGINE_URL", "http://127.0.0.1:4000"
        ),
        "model": ENV.get("ANTHROPIC_MODEL"),
        "max_output_tokens": CLEW_MAX_OUTPUT_TOKENS,
        "max_turns": 60,  # CLI flag literal; bump via runner edit if changed
        "claude_bin": CLAUDE or _resolve_claude_bin(),
    }
    (rundir / "run_config.json").write_text(json.dumps(run_config, indent=2))

    # The claude CLI gets the base allowlist + what its tool shell needs +
    # ENV (engine, model, scitex venv); never the operator's environment.
    env = child_env("SHELL", "TERM", "XDG_RUNTIME_DIR", "SCITEX_DIR", extra=ENV)
    # --engine flag wins over CLEW_ENGINE_URL env wins over default.
    if engine_url:
        env["ANTHROPIC_BASE_URL"] = engine_url
    env["CLAUDE_CONFIG_DIR"] = str(rundir / ".claude_cfg")
    claude_bin = CLAUDE or _resolve_claude_bin()
    out_log = rundir / "solver.jsonl"
    err_log = rundir / "solver.err"
    try:
        with open(out_log, "w") as o, open(err_log, "w") as e:
            subprocess.run(
                [
                    claude_bin,
                    "-p",
                    prompt,
                    "--model",
                    "qwen36-35b-a3b",
                    "--permission-mode",
                    "bypassPermissions",
                    "--output-format",
                    "stream-json",
                    "--verbose",
                    "--max-turns",
                    "60",
                ],
                cwd=str(rundir),
                env=env,
                stdout=o,
                stderr=e,
                timeout=timeout,
                check=False,
            )
    except subprocess.TimeoutExpired:
        # Wall-clock timeout — distinct from no-claims / context-exceeded.
        return (capsule_id, "timeout", 0)
    # Subprocess returned. Disambiguate outcome per the 5-status taxonomy
    # (operator 2026-05-31): ok / abstain / timeout / context-exceeded / error.
    claims = rundir / "data/results/claims.json"
    if claims.exists():
        try:
            n = len(json.loads(claims.read_text()).get("claims", []))
            return (capsule_id, "ok", n)
        except Exception:
            return (capsule_id, "bad-json", 0)
    return (capsule_id, _classify_no_claims(rundir), 0)


# Markers we treat as the model genuinely declining (vs budget blow-out).
_ABSTAIN_PATTERNS = (
    "BLOCKER:", "i cannot determine", "i cannot answer",
    "i am unable to", "unable to determine", "insufficient information",
)


def _classify_no_claims(rundir: Path) -> str:
    """Read solver.jsonl tail to pick a distinct status when no claims.json
    was produced. Returns context-exceeded / abstain / error.
    Operator 2026-05-31: 'no-claims' must not be a catch-all.
    """
    sj = rundir / "solver.jsonl"
    if not sj.exists():
        return "error"
    last = None
    last_assistant_text = ""
    try:
        with open(sj) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    j = json.loads(line)
                except Exception:
                    continue
                last = j
                if (j.get("type") == "assistant"
                        and isinstance(j.get("message"), dict)):
                    for c in j["message"].get("content") or []:
                        if isinstance(c, dict) and c.get("type") == "text":
                            t = c.get("text", "")
                            if t:
                                last_assistant_text = t
    except Exception:
        return "error"
    if last is None:
        return "error"
    if last.get("type") == "result":
        txt = (last.get("result") or "") + " " + last_assistant_text
        if ("ContextWindowExceededError" in txt
                or "context_length_exceeded" in txt
                or "maximum context length" in txt.lower()):
            return "context-exceeded"
        if last.get("api_error_status") in (400, 413) and "token" in txt.lower():
            return "context-exceeded"
        if last.get("is_error"):
            return "error"
        low = txt.lower()
        if any(pat.lower() in low for pat in _ABSTAIN_PATTERNS):
            return "abstain"
        return "error"
    return "error"


def build_argparser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Clew real-experiment batch runner (host-side).",
    )
    ap.add_argument("--cohort", required=True, choices=list(COHORT_DIRS))
    ap.add_argument("--arm", required=True, choices=["scitex", "plain"])
    ap.add_argument("--capsules", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--parallel", type=int, default=8)
    ap.add_argument("--timeout", type=int, default=14400)  # 4h safety net; operator 2026-05-31: 540s/900s caps were starving multi-turn reasoning
    ap.add_argument(
        "--engine",
        default=None,
        help="LiteLLM engine URL; overrides $CLEW_ENGINE_URL if set.",
    )
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_argparser()
    a = ap.parse_args(argv)

    if a.capsules:
        caps = [c.strip() for c in a.capsules.split(",") if c.strip()]
    else:
        listf = (
            REPO
            / "scripts/cohorts"
            / COHORT_CAPSULE_LIST_DIRS[a.cohort]
            / "capsules.txt"
        )
        caps = [l.strip() for l in listf.read_text().splitlines() if l.strip()]
        # keep only capsules that actually have extracted data
        cap_root = REPO / "data" / COHORT_DIRS[a.cohort] / "src/capsules_extracted"
        caps = [c for c in caps if (cap_root / c).exists()]
    if a.limit:
        caps = caps[: a.limit]
    print(
        f"[runner] cohort={a.cohort} arm={a.arm} capsules={len(caps)} "
        f"parallel={a.parallel} timeout={a.timeout}s",
        flush=True,
    )

    results = []
    with ThreadPoolExecutor(max_workers=a.parallel) as ex:
        futs = {
            ex.submit(run_one, a.cohort, c, a.arm, a.timeout, a.engine): c
            for c in caps
        }
        for fut in as_completed(futs):
            cid, status, n = fut.result()
            results.append((cid, status, n))
            print(f"[done] {cid:12s} {status:12s} n_claims={n}", flush=True)

    ok = sum(1 for _, s, _ in results if s == "ok")
    print(
        f"[runner] FINISHED arm={a.arm}: {ok}/{len(results)} produced claims",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
