"""Directory-tree rendering for the prompt's "Directory Structure" block.

Extracted from ``_emit.py`` 2026-06-04 to keep the orchestrator under
the project's 512-line-per-file limit. The single-root renderer
(``_render_directory_tree``) and the multi-root composer
(``_render_multi_root_tree``) live here together because they share
the same configuration (depth/width caps, file-only leaf collapse,
dotfile drop policy) and one wraps the other.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path


def _render_directory_tree(
    root: Path,
    *,
    max_depth: int = 3,
    max_per_dir: int = 12,
    container_label: str = "/input",
) -> str:
    """Render a tree-like view of ``root`` for inlining into the prompt.

    Goals:
    - High-signal: the agent gets the SHAPE of the capsule it's working
      with (which directories exist, roughly how many files where) at a
      glance, without having to ``ls -R`` blind on startup.
    - Width-capped: directories with > ``max_per_dir`` entries get
      truncated with a ``... (N more entries)`` line.
    - File-only leaf dirs collapse: a directory full of files (no
      subdirs) with > ``max_per_dir`` files is shown as
      ``dirname/  (N files: K .ext, J .ext2, ...)`` — extension
      breakdown rather than naming every file. Cheap shape signal,
      tiny token cost. E.g. a 200-file Physionet dump renders as one
      line rather than 200.
    - Hidden files (dotfiles like .DS_Store, .gitignore) dropped — they
      are noise and platform-specific.
    - Returns the empty marker ``"(no tree available — capsule path not
      found on this host)"`` if ``root`` is missing. The generator runs
      on a SAC SIF without host-FS access in some paths (e.g. a Spartan
      compute node where the capsule dir IS visible but a smoke from
      operator-laptop where it sometimes isn't); we degrade gracefully
      so spec generation never hard-FATALs on a missing inventory.

    Tested in tests/scripts/cohorts/_shared/spec/test_spec_emitter.py.
    """
    if not root.exists():
        return (
            f"{container_label}/\n"
            "(no tree available — host path not visible at spec-emit time)"
        )

    lines = [f"{container_label}/"]

    def is_file_only(d: Path) -> bool:
        try:
            for e in d.iterdir():
                if e.is_dir() and not e.name.startswith("."):
                    return False
            return True
        except OSError:
            return True

    def summarize_files(d: Path) -> str:
        try:
            files = [
                e for e in d.iterdir()
                if e.is_file() and not e.name.startswith(".")
            ]
        except OSError:
            return "(unreadable)"
        if not files:
            return "(empty)"
        exts = Counter(e.suffix or "(noext)" for e in files)
        top = exts.most_common(4)
        ext_str = ", ".join(f"{c} {ext}" for ext, c in top)
        more = len(exts) - len(top)
        if more > 0:
            ext_str += f", +{more} more ext"
        return f"({len(files)} files: {ext_str})"

    def walk(d: Path, prefix: str, depth: int) -> None:
        if depth >= max_depth:
            return
        try:
            raw = sorted(
                d.iterdir(),
                key=lambda p: (not p.is_dir(), p.name),
            )
        except (PermissionError, OSError):
            return
        entries = [e for e in raw if not e.name.startswith(".")]
        truncated = len(entries) > max_per_dir
        shown = entries[: max_per_dir - 1] if truncated else entries
        for i, e in enumerate(shown):
            is_last = (i == len(shown) - 1) and not truncated
            conn = "└── " if is_last else "├── "
            if e.is_dir():
                # File-only leaf dir with > max_per_dir files →
                # one-line ext-breakdown summary; do NOT recurse.
                try:
                    raw_kids = list(e.iterdir())
                except OSError:
                    raw_kids = []
                visible_kids = [k for k in raw_kids if not k.name.startswith(".")]
                if is_file_only(e) and len(visible_kids) > max_per_dir:
                    summary = summarize_files(e)
                    lines.append(f"{prefix}{conn}{e.name}/  {summary}")
                else:
                    lines.append(f"{prefix}{conn}{e.name}/")
                    next_prefix = prefix + ("    " if is_last else "│   ")
                    walk(e, next_prefix, depth + 1)
            else:
                lines.append(f"{prefix}{conn}{e.name}")
        if truncated:
            extra = len(entries) - len(shown)
            lines.append(f"{prefix}└── ... ({extra} more entries)")

    # An EXISTING but empty directory (e.g. a freshly-mkdir'd /workdir
    # at spec-emit time) walks to nothing and we'd emit just the header.
    # Add an explicit "(empty)" hint so the agent can tell the difference
    # between "I'm reading an empty inventory" and "the tree got
    # truncated for some other reason".
    walk(root, "", 0)
    if len(lines) == 1:
        try:
            visible = [
                e for e in root.iterdir() if not e.name.startswith(".")
            ]
        except OSError:
            visible = []
        if not visible:
            lines.append("(empty — writable scratch)" if container_label
                         == "/workdir" else "(empty)")
    return "\n".join(lines)


def _render_multi_root_tree(
    roots: dict[str, Path | None],
    *,
    max_depth: int = 3,
    max_per_dir: int = 12,
) -> str:
    """Render trees of multiple roots, one section per root.

    ``roots`` is an ordered dict mapping container-label (e.g.
    ``"/input"``) → host Path (or None). Each section is the output
    of ``_render_directory_tree`` for that root, separated by a blank
    line. None or missing host paths yield the same graceful marker
    that single-root rendering uses.

    Operator brief (Telegram msg 599, 2026-06-04): "tree /input
    /questions /prompts /workdir がいいのでは？" — show the agent the
    FULL inventory of every bind they have access to, not just the
    primary /input tree, so they see the questions JSON layout, the
    CLEW_EVAL_ADAPTER.md location, AND that /workdir starts empty.
    """
    sections = []
    for label, host_path in roots.items():
        # /workdir is the agent's WRITABLE scratch space and is meant
        # to start empty for every run. The host-side dir may contain
        # artifacts from a prior re-run of the same capsule (the
        # launcher mkdir's it pre-POST but does not clear it), which
        # would leak prior outputs into the prompt. Force the rendered
        # view to "(empty — writable scratch)" so the agent's mental
        # model matches the SAC contract regardless of disk state.
        if label == "/workdir":
            sections.append(f"{label}/\n(empty — writable scratch)")
            continue
        if host_path is None:
            sections.append(
                f"{label}/\n"
                "(no tree available — host path not supplied)"
            )
        else:
            sections.append(
                _render_directory_tree(
                    host_path,
                    max_depth=max_depth,
                    max_per_dir=max_per_dir,
                    container_label=label,
                )
            )
    return "\n\n".join(sections)
