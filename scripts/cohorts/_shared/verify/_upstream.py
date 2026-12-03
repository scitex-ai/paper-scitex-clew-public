"""Best-effort hook to load CORE-Bench's upstream ``evaluations.py``.

The verifier mirrors the upstream scoring rules in stdlib for
portability (no numpy / scipy / openai / backoff / tqdm required); the
upstream module remains the authoritative spec. This loader is a
no-op when the upstream module isn't present or its hard deps aren't
importable.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path


def try_load_upstream_evaluations(oracle_dir: Path):
    """Best-effort load of CORE-Bench ``evaluations.py`` as a module.

    Returns the module on success, or ``None`` if its hard deps aren't
    importable in this environment.
    """
    p = oracle_dir / "evaluations.py"
    if not p.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location("corebench_evaluations", p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None
