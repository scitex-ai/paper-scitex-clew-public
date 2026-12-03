"""Hermes plugin: non-blocking SciTeX lint feedback (A3 treatment).

Why a plugin and not a config.yaml shell hook: Hermes ignores a shell hook's
stdout on ``post_tool_call`` (observer) and only takes a plain STRING from a
``transform_tool_result`` callback, which shell hooks cannot return. So the
one feedback channel that does not block the tool call is this in-process
``transform_tool_result`` callback. All logic lives in
``$HERMES_HOME/stx-gate/stx_gate.py feedback`` (the same script the blocking
shell hooks run); this file only appends its output to the tool result.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

#: Staged next to this plugin in the same profile (arms.yaml ``hermes.files``).
GATE = (
    Path(os.environ.get("HERMES_HOME", "/home/agent/.hermes"))
    / "stx-gate"
    / "stx_gate.py"
)
PYTHON = "/opt/venv-agent/bin/python"
#: Tools through which an agent creates or changes a script.
TOOLS = {"write_file", "patch", "terminal", "execute_code"}
TIMEOUT_S = 280

# Wire (de)serialisation of stdin / tool results — not research I/O.
_dumps = json.dumps  # stx-allow: STX-IO006
_loads = json.loads  # stx-allow: STX-IO006


def _feedback(tool_name=None, args=None, result=None, **_kw):
    if tool_name not in TOOLS or not isinstance(result, str):
        return None
    payload = {
        "tool_name": tool_name,
        "tool_input": args if isinstance(args, dict) else None,
    }
    try:
        proc = subprocess.run(
            [PYTHON, str(GATE), "feedback"],
            input=_dumps(payload, default=str),
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = proc.stdout.strip()
    if not text:
        return None
    try:
        doc = _loads(result)
    except ValueError:
        doc = None
    if isinstance(doc, dict):
        doc["scitex_lint"] = text
        return _dumps(doc, ensure_ascii=False)
    return f"{result}\n\n{text}"


def register(ctx):
    ctx.register_hook("transform_tool_result", _feedback)
