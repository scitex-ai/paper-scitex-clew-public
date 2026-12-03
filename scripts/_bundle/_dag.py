"""DAG rendering for a per-capsule clew sqlite database.

The agent OPTIONALLY writes a clew store (canonical:
``.scitex/clew/runtime/clew.db``, scitex-clew ≥0.10; legacy layouts
used ``db.sqlite`` and/or the flat ``.scitex/clew/`` dir) if it called
``scitex_clew.start_tracking()`` inside its generated scripts. Most
cohort-B scitex capsules currently emit plain Python with no Clew
registration, so the bundle's DAG slot will be empty for most capsules
today; we write a status file (``dag_status.txt``) explaining what
happened so the operator can audit prompt-compliance empirically.

This module never raises on missing deps: ``scitex_clew`` not
importable, sqlite missing, render failure - all are captured as a
status string. The bundle script can continue.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


def find_clew_db(capsule_rundir: Path) -> Path | None:
    """Locate the per-capsule clew sqlite, if the agent created one.

    Same search order as the cohort post-steps
    (``scripts/cohorts/_shared/verify/render_dag.py``): canonical
    ``runtime/clew.db`` first, then the legacy ``db.sqlite`` /
    flat-layout names. Size-0 files are treated as missing.
    """
    candidates = [
        capsule_rundir / ".scitex" / "clew" / "runtime" / "clew.db",
        capsule_rundir / ".scitex" / "clew" / "runtime" / "db.sqlite",
        capsule_rundir / ".scitex" / "clew" / "clew.db",
        capsule_rundir / ".scitex" / "clew" / "db.sqlite",
    ]
    for candidate in candidates:
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
    return None


def render_dag(
    db_path: Path,
    out_dir: Path,
    *,
    basename: str = "dag",
) -> dict[str, Any]:
    """Attempt to render the clew DAG to SVG (+ PNG if available).

    Returns a dict ``{status, message, artefacts: [...] }`` where
    ``status`` is one of ``rendered``, ``render_failed``,
    ``no_clew_module``. Never raises.
    """
    artefacts: list[str] = []
    try:
        import scitex_clew  # noqa: F401, WPS433
    except Exception as exc:  # noqa: BLE001 - we want to capture *anything*
        return {
            "status": "no_clew_module",
            "message": f"scitex_clew not importable: {exc!r}",
            "artefacts": artefacts,
        }
    try:
        # Try a few known render entry points; we don't pin a specific
        # scitex_clew version. ``render_dag(db_path, out_path)`` is the
        # one we currently use in scripts/exp_09_clew_levels.py; if the
        # installed scitex_clew uses a different name we fall through.
        renderers = []
        for name in ("render_dag", "to_svg", "graph_to_svg"):
            fn = getattr(scitex_clew, name, None)
            if callable(fn):
                renderers.append((name, fn))
        if not renderers:
            return {
                "status": "render_failed",
                "message": "no known render entry point on scitex_clew",
                "artefacts": artefacts,
            }
        out_dir.mkdir(parents=True, exist_ok=True)
        svg_out = out_dir / f"{basename}.svg"
        png_out = out_dir / f"{basename}.png"
        last_err: Exception | None = None
        for name, fn in renderers:
            try:
                fn(str(db_path), str(svg_out))
                if svg_out.exists() and svg_out.stat().st_size > 0:
                    artefacts.append(svg_out.name)
                    # Optional: PNG via same fn signature
                    try:
                        fn(str(db_path), str(png_out))
                        if png_out.exists() and png_out.stat().st_size > 0:
                            artefacts.append(png_out.name)
                    except Exception:
                        pass
                    return {
                        "status": "rendered",
                        "message": f"rendered via scitex_clew.{name}",
                        "artefacts": artefacts,
                    }
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                continue
        return {
            "status": "render_failed",
            "message": f"all renderers failed; last error: {last_err!r}",
            "artefacts": artefacts,
        }
    except Exception as exc:  # noqa: BLE001 - defensive umbrella
        return {
            "status": "render_failed",
            "message": f"unexpected error: {exc!r}",
            "artefacts": artefacts,
        }


def write_dag_status(
    out_dir: Path,
    status: str,
    message: str = "",
) -> Path:
    """Write a human-readable ``dag_status.txt`` next to the artefacts."""
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "dag_status.txt"
    body = status
    if message:
        body = f"{status}\n{message}\n"
    else:
        body = f"{status}\n"
    p.write_text(body)
    return p
