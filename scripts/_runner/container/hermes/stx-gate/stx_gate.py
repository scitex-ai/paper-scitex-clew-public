"""SciTeX gate for a Hermes agent (A3 treatment). Runs INSIDE the container.

Staged into the per-run HERMES_HOME only for arms whose ``hermes:`` block in
arms.yaml lists it; an arm without that block (A0) never sees this file.
Stdlib only: it runs under the agent venv's python but imports nothing from it.

Three entry points, one state file (``$HERMES_HOME/stx-gate/state.json``):

* ``stx_gate.py`` as a Hermes SHELL HOOK on ``pre_verify`` (config.yaml
  ``hooks:``; fires when the agent is about to finish after editing files):
  the finish gate. Refuses to finish (``{"action": "continue", "message"}``)
  unless ``clew verify --strict`` exits 0 or the agent honestly ABSTAINS (no
  claims registered AND no standalone number in its final answer) — the
  semantics of scripts/harness/to_home/.claude/hooks/stop/clew_verify_gate.sh,
  with the final answer in place of submission.json.

* ``stx_gate.py feedback`` from the ``stx-lint-feedback`` plugin's
  ``transform_tool_result`` hook: NON-BLOCKING. Prints the findings of every
  script that changed since the agent last saw its lint result (warnings and
  errors). Shell hooks cannot do this: Hermes
  ignores their output on post_tool_call / transform_tool_result.

Linting is ``scitex-dev linter validate-files <file> --json`` per changed
``.py`` file under ``<project>/scripts`` (cached by content sha256). Every
decision is appended to ``$STX_GATE_LOG`` (default /out/stx_gate.jsonl) so the
host can report which findings the agent was shown.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

PROJECT = Path(os.environ.get("STX_GATE_PROJECT", "/work/project"))
VENV_BIN = Path(os.environ.get("STX_GATE_VENV_BIN", "/opt/venv-agent/bin"))
HOME = Path(os.environ.get("HERMES_HOME", "/home/agent/.hermes"))
STATE = Path(os.environ.get("STX_GATE_STATE", HOME / "stx-gate" / "state.json"))
LOG = Path(os.environ.get("STX_GATE_LOG", "/out/stx_gate.jsonl"))
LINT_TIMEOUT_S = 120
VERIFY_TIMEOUT_S = 150
#: clew verify exit code for "no claims registered" (as in clew_verify_gate.sh).
CLEW_NO_CLAIMS = 20
#: A reported number: a standalone numeric token (``0.5``, ``= 12``, ``-3e2``),
#: not a digit inside a word or path (``scripts/01_x.py``). Honest-abstention test.
REPORTED_NUMBER = re.compile(r"(?<![\w/.-])[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![\w/])")
SKIP_DIRS = {"__pycache__", ".git", ".scitex"}


# ------------------------------------------------------------------ state ---


def _load_state() -> dict:
    try:
        return json.loads(STATE.read_text())  # stx-allow: STX-IO006 (stdlib-only hook; must not touch the Clew store)
    except (OSError, ValueError):
        return {"lint": {}, "seen": {}}


def _save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, sort_keys=True))  # stx-allow: STX-IO006 (stdlib-only hook; must not touch the Clew store)
    tmp.replace(STATE)


def _log(record: dict) -> None:
    try:
        with open(LOG, "a") as fh:
            fh.write(json.dumps({"t": round(time.time(), 3), **record}) + "\n")  # stx-allow: STX-IO006 (stdlib-only hook; must not touch the Clew store)
    except OSError:
        pass


# ------------------------------------------------------------------- lint ---


def scripts(project: Path | None = None) -> list[str]:
    """Project-relative ``scripts/**/*.py``, skipping session output dirs."""
    project = project or PROJECT
    root = project / "scripts"
    if not root.is_dir():
        return []
    out = []
    for p in sorted(root.rglob("*.py")):
        rel = p.relative_to(project)
        if any(part in SKIP_DIRS or part.endswith("_out") for part in rel.parts[:-1]):
            continue
        out.append(rel.as_posix())
    return out


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def lint_file(rel: str, project: Path | None = None) -> dict:
    """``{"issues": [...], "errors": n, "warnings": n}`` or ``{"lint_error": ...}``."""
    project = project or PROJECT
    argv = [str(VENV_BIN / "scitex-dev"), "linter", "validate-files", rel, "--json"]
    try:
        p = subprocess.run(
            argv, cwd=project, capture_output=True, text=True, timeout=LINT_TIMEOUT_S
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"lint_error": f"{type(exc).__name__}: {exc}"}
    try:
        doc = json.loads(p.stdout)  # stx-allow: STX-IO006 (stdlib-only hook; must not touch the Clew store)
    except ValueError:
        return {"lint_error": f"exit {p.returncode}: {(p.stderr or p.stdout)[-400:]}"}
    issues = []
    for key, entry in doc.items():
        if key.startswith("_") or not isinstance(entry, dict):
            continue
        issues += entry.get("issues") or []
    return {
        "issues": issues,
        "errors": sum(i.get("severity") == "error" for i in issues),
        "warnings": sum(i.get("severity") == "warning" for i in issues),
    }


def refresh(state: dict, project: Path | None = None) -> list[str]:
    """Lint every script whose content changed since its cached result."""
    project = project or PROJECT
    linted = []
    current = scripts(project)
    for rel in current:
        sha = _sha(project / rel)
        cached = state["lint"].get(rel)
        if cached and cached.get("sha") == sha:
            continue
        state["lint"][rel] = {"sha": sha, **lint_file(rel, project)}
        linted.append(rel)
    for gone in set(state["lint"]) - set(current):
        del state["lint"][gone]
    return linted


def _fmt_issue(i: dict) -> str:
    sev = "ERROR" if i.get("severity") == "error" else i.get("severity", "?").upper()
    fix = (i.get("suggestion") or "").strip().splitlines()
    tail = f"\n      fix: {fix[0]}" if fix else ""
    return (
        f"    {sev} {i.get('rule_id')} line {i.get('line')}: {i.get('message')}{tail}"
    )


def describe(rel: str, res: dict) -> str:
    if "lint_error" in res:
        return f"  {rel}: linter failed ({res['lint_error']})"
    if not res["issues"]:
        return f"  {rel}: clean"
    head = f"  {rel}: {res['errors']} error(s), {res['warnings']} warning(s)"
    return "\n".join([head, *(_fmt_issue(i) for i in res["issues"])])


# ----------------------------------------------------------------- events ---


def feedback(payload: dict, state: dict) -> str:
    """Findings of scripts changed since the agent last saw them (non-blocking)."""
    refresh(state)
    new = sorted(
        rel
        for rel, res in state["lint"].items()
        if state["seen"].get(rel) != res["sha"]
        and (res.get("issues") or "lint_error" in res or rel in state["seen"])
    )
    for rel, res in state["lint"].items():
        if (
            not res.get("issues")
            and "lint_error" not in res
            and rel not in state["seen"]
        ):
            state["seen"][rel] = res["sha"]  # clean on first sight: nothing to say
    if not new:
        return ""
    for rel in new:
        state["seen"][rel] = state["lint"][rel]["sha"]
    text = "SciTeX lint (scitex-dev linter validate-files):\n" + "\n".join(
        describe(rel, state["lint"][rel]) for rel in new
    )
    _log(
        {
            "event": "feedback",
            "tool": payload.get("tool_name"),
            "files": {r: _counts(state["lint"][r]) for r in new},
            "text": text,
        }
    )
    return text


def _counts(res: dict) -> dict:
    if "lint_error" in res:
        return {"lint_error": res["lint_error"]}
    return {
        "errors": res["errors"],
        "warnings": res["warnings"],
        "rules": sorted({i.get("rule_id") for i in res["issues"]}),
    }


def clew_verify(project: Path | None = None) -> tuple[int, str]:
    project = project or PROJECT
    if not os.environ.get("SCITEX_STORE_DSN"):
        # Never let clew fall back to its default (fleet) store.
        return -2, "SCITEX_STORE_DSN is not set in the hook environment"
    argv = [str(VENV_BIN / "clew"), "verify", "--strict", "--json"]
    try:
        p = subprocess.run(
            argv, cwd=project, capture_output=True, text=True, timeout=VERIFY_TIMEOUT_S
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, f"{type(exc).__name__}: {exc}"
    return p.returncode, (p.stdout + p.stderr).strip()


def is_abstention(final_response: str) -> bool:
    """The final answer reports no number: the agent claims nothing."""
    return not REPORTED_NUMBER.search(final_response or "")


def pre_verify(payload: dict, state: dict) -> dict | None:
    """Finish gate: ``clew verify --strict`` exits 0, or honest abstention."""
    final = (payload.get("extra") or {}).get("final_response") or ""
    problems = []
    code, out = clew_verify()
    abstained = code == CLEW_NO_CLAIMS and is_abstention(final)
    if code != 0 and not abstained:
        problems.append(
            f"`clew verify --strict` exited {code}. You may finish only when "
            "every reported number is a registered Clew claim bound to a file "
            "saved by an @stx.session script (verify exits 0), or by ABSTAINING. "
            "For each number either\n"
            "  (a) REPRODUCE it: run the script, save the result through "
            "stx.io.save inside @stx.session, register a claim with "
            "scitex_clew.add_claim(..., source_file=<that saved file>), re-run "
            "`clew verify --strict`; or\n"
            "  (b) ABSTAIN: do not report it (no number in your answer) "
            "and say why it could not be verified.\n"
            "Never hand-code or estimate values.\n\n--- clew verify --strict ---\n"
            + out[-1500:]
        )
    record = {
        "event": "pre_verify",
        "attempt": (payload.get("extra") or {}).get("attempt"),
        "clew_exit": code,
        "abstained": abstained,
        "decision": "continue" if problems else "allow",
    }
    if not problems:
        _log(record)
        return None
    message = "FINISH REFUSED by the SciTeX gate.\n\n" + "\n\n".join(problems)
    _log({**record, "text": message})
    return {"action": "continue", "message": message}


def main(argv: list[str]) -> int:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}  # stx-allow: STX-IO006 (stdlib-only hook; must not touch the Clew store)
    except ValueError:
        payload = {}
    state = _load_state()
    try:
        if argv[1:2] == ["feedback"]:
            text = feedback(payload, state)
            if text:
                sys.stdout.write(text)
            return 0
        event = payload.get("hook_event_name")
        handler = {"pre_verify": pre_verify}.get(event)
        out = handler(payload, state) if handler else None
        if out:
            sys.stdout.write(json.dumps(out))  # stx-allow: STX-IO006 (stdlib-only hook; must not touch the Clew store)
        return 0
    finally:
        _save_state(state)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
