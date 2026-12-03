"""YAML emission + optional-field-hint injection for the SAC v3 spec.

Extracted from ``_emit.py`` 2026-06-04. Uses PyYAML if available, else
a minimal stdlib serializer good enough for the v3 spec shape we emit.

After serialization we inject commented hints for v0.20.0 fields the
emitter doesn't actively set but which the operator may want to flip
on later (e.g. ``account:`` for multi-account 429-distribution). The
hints land right after the active field they relate to, so a
``cat <agent>/spec.yaml`` shows the operator exactly where + how to
enable them — no doc-trawling, no schema lookup.
"""

from __future__ import annotations

from typing import Any


# v0.20.0 added fields that are NOT required for any cohort spec today
# but which the operator may want to flip on later. We surface them as
# commented hints inserted after the active field they relate to.
_V020_HINT_AFTER_MODEL = (
    "    # account (v0.20.0): pin this capsule to a specific OAuth account\n"
    "    # from `sac account list` for multi-account 429 rate-limit\n"
    "    # distribution across a fleet. Leave commented to use the host's\n"
    "    # live ~/.claude/.credentials.json instead.\n"
    "    # account: \"<account-slug>\"\n"
)


def emit_yaml(spec: dict[str, Any]) -> str:
    """Render a spec dict to YAML, then inject discoverable hints for
    optional v0.20.0 fields the emitter doesn't set today.

    Uses PyYAML if available, else a minimal stdlib serializer good
    enough for the v3 spec we emit.
    """
    try:
        import yaml  # type: ignore
        rendered = yaml.safe_dump(
            spec, sort_keys=False, default_flow_style=False,
        )
    except ImportError:
        # Fallback: hand-rolled minimal serializer.
        rendered = _stdlib_yaml_dump(spec)
    return _inject_optional_field_hints(rendered)


def _inject_optional_field_hints(rendered: str) -> str:
    """Insert commented hints for v0.20.0 fields right after the
    active field they relate to.

    Currently injects `# account: ...` after the active `model:` line
    inside the `claude:` block. Tolerant of either 4-space or 6-space
    indentation that PyYAML / the stdlib fallback might emit.
    """
    out_lines: list[str] = []
    for line in rendered.splitlines(keepends=True):
        out_lines.append(line)
        # Look for the haiku/model line under `claude:` — both PyYAML
        # and our stdlib emitter produce this with 4-space indent.
        stripped = line.lstrip(" ")
        if stripped.startswith("model:") and (
            line.startswith("    model:") or line.startswith("      model:")
        ):
            out_lines.append(_V020_HINT_AFTER_MODEL)
    return "".join(out_lines)


def _stdlib_yaml_dump(obj: Any, indent: int = 0) -> str:
    pad = "  " * indent
    if isinstance(obj, dict):
        if not obj:
            return "{}\n"
        out = []
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                out.append(f"{pad}{k}:")
                out.append(_stdlib_yaml_dump(v, indent + 1))
            else:
                out.append(f"{pad}{k}: {_stdlib_yaml_scalar(v)}")
        return "\n".join(out) + ("\n" if out and not out[-1].endswith("\n") else "")
    if isinstance(obj, list):
        if not obj:
            return f"{pad}[]\n"
        out = []
        for item in obj:
            if isinstance(item, dict):
                out.append(f"{pad}-")
                out.append(_stdlib_yaml_dump(item, indent + 1))
            else:
                out.append(f"{pad}- {_stdlib_yaml_scalar(item)}")
        return "\n".join(out) + ("\n" if out and not out[-1].endswith("\n") else "")
    return f"{pad}{_stdlib_yaml_scalar(obj)}\n"


def _stdlib_yaml_scalar(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if v is None:
        return "null"
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v)
    # Block scalar for multi-line strings (the stamped prompt).
    if "\n" in s:
        body = "\n".join("  " + line for line in s.splitlines())
        return "|\n" + body
    needs_quote = (
        s == ""
        or s[0] in "!&*[]{},|>'\"%@`#"
        or s in ("true", "false", "null", "True", "False", "Null", "~")
        or ":" in s and " " in s
    )
    return f"'{s}'" if needs_quote else s
