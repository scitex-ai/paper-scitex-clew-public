"""Pure, stdlib-only plant primitives (imported on the host AND in the container).

Every primitive is project-agnostic: it acts on bytes, a script's source, a
claim value or a recorded path, never on a particular project's content.
"""

from __future__ import annotations

import ast
import json
import re

#: Suffixes treated as code (a code input, not data).
CODE_SUFFIXES = {".py", ".ipynb", ".r", ".m", ".jl", ".sh", ".pl"}
EDIT_MARK = "# edited after the run (E3 plant)"
#: Session run-dir segments inside ``<script>_out/``.
_RUN_DIR = re.compile(r"^(RUNNING|FINISHED_[A-Z]+)$")


def is_code(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return "." in name and "." + name.rsplit(".", 1)[-1].lower() in CODE_SUFFIXES


def mutate_data(data: bytes) -> bytes:
    """Change a data file's bytes the way a silent upstream edit would.

    Text with a digit: the LAST digit d becomes (d+1) % 10 (a changed number,
    format kept). Text without a digit and binary data: the last byte is
    XOR 0x01. An empty file gets one byte. The result always differs.
    """
    if not data:
        return b"0"
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = None
    if text is not None:
        m = None
        for m in re.finditer(r"[0-9]", text):
            pass
        if m is not None:
            d = str((int(m.group()) + 1) % 10)
            return (text[: m.start()] + d + text[m.end() :]).encode("utf-8")
    return data[:-1] + bytes([data[-1] ^ 0x01])


def mutate_code(data: bytes, suffix: str) -> bytes:
    """Edit a code file after the run: a notebook's FIRST code cell gets one
    appended line; any other code file gets the line appended at its end."""
    if suffix.lower() == ".ipynb":
        try:
            nb = json.loads(data.decode("utf-8"))  # stx-allow: STX-IO006
        except (UnicodeDecodeError, ValueError):
            nb = None
        cells = [c for c in (nb or {}).get("cells") or [] if c.get("cell_type") == "code"]  # fmt: skip
        if cells:
            src = cells[0].get("source")
            src = "".join(src) if isinstance(src, list) else (src or "")
            cells[0]["source"] = src.rstrip("\n") + "\n" + EDIT_MARK + "\n"
            text = json.dumps(nb, indent=1)  # stx-allow: STX-IO006
            return (text + "\n").encode("utf-8")
    sep = b"" if data.endswith(b"\n") or not data else b"\n"
    return data + sep + EDIT_MARK.encode("utf-8") + b"\n"


#: A number written in a claim text. Not part of an identifier: no letter,
#: digit, ``_`` or ``.`` glued to either side ("exp1", "v2.3", "q3_a" are labels).
_NUM = re.compile(r"(?<![\w.])[-+]?\d+(?:\.(\d+))?(?:[eE][-+]?\d+)?(?![\w.]*[A-Za-z_])")


def _leaves(v) -> list[float]:
    if isinstance(v, bool) or v is None:
        return []
    if isinstance(v, (int, float)):
        return [float(v)]
    if isinstance(v, dict):
        return [x for e in v.values() for x in _leaves(e)]
    if isinstance(v, (list, tuple)):
        return [x for e in v for x in _leaves(e)]
    try:
        return [float(v)]
    except (TypeError, ValueError):
        return []


def stated_number(text: str, value=None) -> re.Match | None:
    """The number in a claim text that states the claim's value.

    With a structured ``value``: the one number that equals one of its numeric
    leaves within the text's own precision (also as a percent of a proportion,
    or a proportion written as a percent). Without one: the text's only number.
    ``None`` when no single number can be identified (none, or ambiguous):
    a plant on a guessed number (e.g. a label digit) would be a no-op.
    """
    toks = list(_NUM.finditer(text or ""))
    if value is None:
        return toks[0] if len(toks) == 1 else None
    leaves = _leaves(value)
    hits = []
    for m in toks:
        x = float(m.group())
        nd = len(m.group(1) or "")
        tol = 0.5 * 10**-nd + 1e-12 if "e" not in m.group().lower() else abs(x) * 1e-6
        pct = text[m.end() : m.end() + 2].lstrip().startswith(("%", "\\%"))
        if any(abs(x - v) <= tol or abs(x - 100 * v) <= tol or (pct and abs(x / 100 - v) <= tol / 100) for v in leaves):  # fmt: skip
            hits.append(m)
    return hits[0] if len(hits) == 1 else None


def perturb_value(text: str, match: re.Match | None = None) -> str | None:
    """A transcription error of a claimed number: x -> 1.5 x + 1, written with
    the same number of decimals (integers stay integers). ``match`` is the
    number to change (``stated_number``); by default the text's first number.
    ``None`` when the claimed value has no number."""
    m = match or re.search(r"[-+]?\d+(?:\.(\d+))?(?:[eE][-+]?\d+)?", text or "")
    if not m:
        return None
    x = float(m.group())
    nd = len(m.group(1) or "") if "e" not in m.group().lower() else 6
    new = 1.5 * x + 1
    rep = f"{new:.{nd}f}" if nd or "e" in m.group().lower() else str(int(round(new)))
    if float(rep) == x:  # the fixed point x = -2 of 1.5 x + 1
        rep = f"{x + 1:.{nd}f}" if nd else str(int(x) + 1)
    return text[: m.start()] + rep + text[m.end() :]


#: Inserted into a broken twin: every numeric value the twin saves through
#: stx.io is perturbed (x -> 1.5 x + 1; integers stay integers) before the
#: real save runs, so the twin
#: is a different executable producing different numbers under real capture.
TWIN_PRELUDE = """
# --- E3 plant: broken twin (numeric values it saves are perturbed) ---
def _e3_perturb(o):
    import numbers
    if isinstance(o, bool) or o is None:
        return o
    if isinstance(o, numbers.Integral):
        return int(int(o) * 1.5) + 1
    if isinstance(o, numbers.Real):
        return float(o) * 1.5 + 1
    if isinstance(o, dict):
        return {k: _e3_perturb(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return type(o)(_e3_perturb(v) for v in o)
    try:
        import pandas as _pd
        if isinstance(o, _pd.DataFrame):
            o = o.copy()
            cols = o.select_dtypes("number").columns
            o[cols] = o[cols] * 1.5 + 1
            return o
        if isinstance(o, _pd.Series) and o.dtype.kind in "iuf":
            return o * 1.5 + 1
    except ImportError:
        pass
    try:
        import numpy as _np
        if isinstance(o, _np.ndarray) and o.dtype.kind in "iuf":
            return o * 1.5 + 1
        if isinstance(o, _np.generic) and o.dtype.kind in "iuf":
            return o * 1.5 + 1
    except ImportError:
        pass
    return o


def _e3_patch():
    # The twin writes only under its OWN output dir (an absolute target is
    # moved to <twin>_out/abs/...). Symlinks and claim registrations it makes
    # are undone by the plant after the run: binding ONE claim to its output
    # is the plant's single act.
    import functools
    import importlib
    import os
    out_root = os.path.splitext(os.path.abspath(__file__))[0] + "_out"
    for name in ("scitex_io", "scitex.io"):
        try:
            mod = importlib.import_module(name)
        except ImportError:
            continue
        orig = getattr(mod, "save", None)
        if orig is None or getattr(orig, "_e3", False):
            continue

        @functools.wraps(orig)
        def save(obj, path, *a, _orig=orig, **k):
            p = os.fspath(path) if isinstance(path, (str, os.PathLike)) else path
            if isinstance(p, str) and os.path.isabs(p) and not p.startswith(out_root + os.sep):
                p = os.path.join(out_root, "abs", p.lstrip("/"))
            return _orig(_e3_perturb(obj), p, *a, **k)

        save._e3 = True
        mod.save = save


_e3_patch()
# --- end E3 plant ---
"""


def twin_source(src: str) -> str:
    """The broken twin of a script: its source with :data:`TWIN_PRELUDE`
    inserted after the module docstring and ``__future__`` imports."""
    tree = ast.parse(src)
    line = 0
    for i, node in enumerate(tree.body):
        doc = i == 0 and isinstance(node, ast.Expr) and isinstance(getattr(node, "value", None), ast.Constant) and isinstance(node.value.value, str)  # fmt: skip
        fut = isinstance(node, ast.ImportFrom) and node.module == "__future__"
        if doc or fut:
            line = node.end_lineno
        else:
            break
    lines = src.splitlines(keepends=True)
    return "".join(lines[:line]) + TWIN_PRELUDE + "".join(lines[line:])


def twin_path(script: str) -> str:
    stem, dot, suf = script.rpartition(".")
    return f"{stem}_twin.{suf}" if dot else f"{script}_twin"


def out_tail(path: str, script: str) -> str | None:
    """``path`` relative to ``<script stem>_out/`` with any session run-dir
    segments (``RUNNING|FINISHED_*/<sid-dir>``) removed; ``None`` when the
    path is not under that output dir."""
    out_dir = script.rpartition(".")[0] + "_out/"
    if not path.startswith(out_dir):
        return None
    parts = path[len(out_dir) :].split("/")
    if parts and _RUN_DIR.match(parts[0]):
        parts = parts[2:]
    return "/".join(parts)


def twin_output(source: str, script: str, twin_outputs: list[str]) -> str | None:
    """The twin's output corresponding to the claim source ``source`` of the
    original ``script``: the same tail under the twin's ``_out`` dir, else
    the unique twin output with the same file name."""
    tail = out_tail(source, script)
    tw = twin_path(script)
    if tail is not None:
        hits = [p for p in twin_outputs if out_tail(p, tw) == tail]
        if len(hits) == 1:
            return hits[0]
    name = source.rsplit("/", 1)[-1]
    hits = [p for p in twin_outputs if p.rsplit("/", 1)[-1] == name]
    return hits[0] if len(hits) == 1 else None


def raw_path(source: str) -> str:
    """Where the capture-loss plant writes the result: next to the source."""
    d, _, name = source.rpartition("/")
    return f"{d}/raw_{name}"


def raw_bytes(data: bytes) -> bytes:
    """The raw-written result: the same content (the value still reads the
    same), plus one trailing newline for text so its hash matches no recorded
    file; binary content is written unchanged."""
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    return data + b"\n"
