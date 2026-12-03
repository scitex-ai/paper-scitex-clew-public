"""Claude Code PreToolUse decisions for this repository's agent-runtime guards.

Run by the thin wrappers in ``.claude/hooks/paper/`` (registered in
``.claude/settings.json``). Each decision is a pure function of the hook
event and the session environment, so tests call it directly.

heldout  -- block Read/Grep/Glob/Bash/Edit/Write/NotebookEdit calls that name
            held-out material (config/heldout_paths.txt). Checked: file and
            notebook paths (and their resolved symlink targets), Grep/Glob
            ``path``/``glob``/``pattern``, and the whole Bash command string.
            Operator unlock for a post-freeze evaluation session ONLY: start
            Claude with PAPER_HELDOUT_UNLOCK=<reason>; a variable set inside a
            Bash command does not reach the hook.
store    -- block a Bash command that runs a store-opening tool (clew,
            scitex-writer compile, register_claims, the compile script)
            unless the DSN it will see passes the private-store guard: an
            inline ``SCITEX_STORE_DSN=...`` in the command, else the session's.
            ``make`` targets carry their own guard and are not intercepted.
"""

from __future__ import annotations

import os
import re

from scripts._store._guard import UnsafeStoreError, check_private_dsn

from ._heldout import match

HELDOUT_MSG = (
    "BLOCKED (held-out material): this {tool} call names /{hit}/.\n"
    "Cohorts B and C (and post-freeze material) are held out during development:\n"
    "do not read, list or search their data, oracle answers, run outputs or\n"
    "failures (_skills/paper-scitex-clew/SKILL.md). Patterns:\n"
    "config/heldout_paths.txt; rule map: docs/ENFORCEMENT.md. For a post-freeze\n"
    "evaluation the OPERATOR starts the session with PAPER_HELDOUT_UNLOCK=<reason>."
)
STORE_MSG = (
    "BLOCKED (fleet store): `{tool_cmd}` opens a clew/writer store, and the DSN it\n"
    "would use is not this paper's private store: {reason}\n"
    "Use the make target (it sets and checks the private DSN), or prefix the\n"
    "command with SCITEX_STORE_DSN=<private DSN> (see `python -m scripts._store check`)."
)
#: A store-opening program in COMMAND position (start of the command or after
#: ; && || | ( or a newline, past env assignments and wrappers), so a commit
#: message or a grep pattern that merely mentions "clew verify" is not caught.
_STORE_TOOLS = re.compile(
    r"(?:^|[;&|(\n])\s*(?:\w+=\S*\s+)*(?:(?:timeout\s+\S+|env|nohup|setsid|uv\s+run)\s+)*"
    r"((?:scitex-)?clew\s+(?!--help|-h\b|--version|-V\b)\S+|scitex-writer\s+(?:compile|claim)\S*"
    r"|(?:\S*python3?\s+)?\S*register_claims\.py|(?:bash\s+)?\S*paper/compile\.sh)"
)
_INLINE_DSN = re.compile(r"""SCITEX_STORE_DSN=(?:'([^']*)'|"([^"]*)"|(\S+))""")


def _paths(tool: str, args: dict) -> list[str]:
    if tool == "Bash":
        return [args.get("command", "")]
    out = []
    for key in ("file_path", "notebook_path", "path", "glob"):
        value = args.get(key)
        if isinstance(value, str) and value:
            out.append(value)
            if key != "glob":
                out.append(os.path.realpath(value))
    if tool == "Glob" and isinstance(args.get("pattern"), str):
        out.append(args["pattern"])
    return out


def decide_heldout(event: dict, environ: dict) -> str | None:
    """The block message, or None to allow."""
    if environ.get("PAPER_HELDOUT_UNLOCK"):
        return None
    tool = event.get("tool_name", "")
    for text in _paths(tool, event.get("tool_input") or {}):
        hit = match(text)
        if hit:
            return HELDOUT_MSG.format(tool=tool, hit=hit)
    return None


def decide_store(event: dict, environ: dict) -> str | None:
    if event.get("tool_name") != "Bash":
        return None
    command = (event.get("tool_input") or {}).get("command", "")
    found = _STORE_TOOLS.search(command)
    if not found:
        return None
    inline = _INLINE_DSN.search(command)
    dsn = (
        next(g for g in inline.groups() if g is not None)
        if inline
        else environ.get("SCITEX_STORE_DSN")
    )
    try:
        check_private_dsn(dsn)
    except UnsafeStoreError as exc:
        return STORE_MSG.format(tool_cmd=found.group(1).strip(), reason=exc)
    return None


DECISIONS = {"heldout": decide_heldout, "store": decide_store}
