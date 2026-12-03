#!/usr/bin/env python3
"""Fig. 1: the running example's slice and the material it replaces.

DEVELOPMENT values. Draws the figure from the two evidence files that
scripts/paper/summarise_fig1_slice.py wrote into ``data/paper_fig1/`` (read
with ``stx.io.load``, so this run's lineage starts at that run):

* A, ``slice_l1.json``: the level-1 slice of the running-example claim
  (``CONFIG.FIG1.FIG1.CLAIM_ID``), grouped by kind of input, as boxes
  (figrecipe ``Diagram``, mm coordinates);
* B, ``slice_counts.csv``: files and MB of the archived E3 run directory and
  of the slice at levels 0 and 1 (one marker per material on a log axis,
  ``ax.stx_line``, ``fr.subplots`` in mm; bars would need an arbitrary log-axis baseline).

The two panels are drawn in a temporary directory and composed with
``fr.compose`` in mm mode, each at the size it was rendered at (no rescaling),
into ``scripts/paper/plot_fig1_running_example_out/01_running_example.jpg``,
which the manuscript's ``caption_and_media/01_running_example.jpg`` symlinks
to. The figure is exactly as wide as the manuscript template includes it
(``FIGURE_WIDTH_MM`` in config/FIG1.yaml, with the derivation), so LaTeX
places it at 100 % and the SCITEX font sizes are the printed sizes; the script
fails if the saved figure has any other width.

Captions are recorded with figrecipe in manuscript mode: each panel and the
composed figure carry their caption in the recipe and its ``.tex`` sidecar,
and nothing is drawn onto the canvas, because the manuscript typesets the
caption (``01_running_example.tex``, whose numbers are claims).
"""

import math
import os
import sys
import tempfile
from pathlib import Path

import figrecipe as fr
import numpy as np
import pandas as pd
import scitex as stx
from PIL import Image

_SCRIPTS_DIR = next(
    (
        p
        for p in Path(__file__).resolve().parents
        if (p / "_shared/_paths.py").is_file()
    ),
    None,
)
if _SCRIPTS_DIR is None:
    raise RuntimeError(f"scripts/_shared/_paths.py not found above {__file__}")
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from _shared._paths import project_root

# The evidence producer's labels and file classification, so both scripts
# agree on what each slice file is.
from paper.summarise_fig1_slice import KINDS, LEVEL_ROW, RAW, file_kind

PROJECT_ROOT = str(project_root(__file__))
EVIDENCE_DIR = os.path.join(PROJECT_ROOT, "data", "paper_fig1")
#: The session's own output directory (``<script>_out/``). The manuscript's
#: ``caption_and_media/01_running_example.jpg`` is a committed symlink to this
#: file (the writer's media-provenance check: media resolve under scripts/).
FIGURE_PATH = os.path.join(
    os.path.splitext(os.path.abspath(__file__))[0] + "_out", "01_running_example.jpg"
)


# ---------------------------------------------------------------- panel A
def slice_groups(sl_dict, run_script):
    """The level-1 slice grouped for drawing: inputs by kind, kept output,
    dropped outputs, the run's script. Every number is counted here."""
    (sid,) = sl_dict["runs"]
    inputs = [
        e["source"].removeprefix("file:")
        for e in sl_dict["edges"]
        if e["kind"] == "input"
    ]
    external = {f["path"] for f in sl_dict["files"] if f["external"]}
    by_kind = {k: [] for k in KINDS}
    for path in inputs:
        by_kind[file_kind(path, path in external)].append(path)
    (target,) = sl_dict["targets"]
    return {
        "sid": sid,
        "script": os.path.basename(run_script),
        "inputs": by_kind,
        "target": target,
        "dropped": sl_dict["dropped_outputs"].get(sid, []),
    }


#: Input box title and subtitle per kind of slice file.
_INPUT_LABELS = {
    "config": ("config", "config/*.yaml"),
    "code": ("code", "project modules"),
    "data": ("data", "in-project inputs"),
    "external": ("external", "not bundled"),
}


def draw_slice(groups, claim_id, w_mm, h_mm, edge_mm):
    """Panel A: the level-1 slice, bottom (inputs) to top (claim).

    figrecipe Diagram, mm coordinates: ``x_mm``/``y_mm`` are box centres and
    y grows upwards. The input row spans the panel width, ``edge_mm`` from
    each side, so the panel is as wide as it was drawn. Box text is counted
    from the slice (``groups``)."""
    d = fr.Diagram(width_mm=w_mm, height_mm=h_mm, padding_mm=0)
    shown = [k for k in ("config", "code", "data", "external") if groups["inputs"][k]]
    gap = 3.0
    col_w = (w_mm - 2 * edge_mm - gap * (len(shown) - 1)) / len(shown)
    for i, kind in enumerate(shown):
        paths = groups["inputs"][kind]
        title, sub = _INPUT_LABELS[kind]
        names = sorted(os.path.basename(p) for p in paths)
        d.add_box(
            kind,
            f"{title} ({len(paths)} files)",
            subtitle=sub,
            content=names if kind == "external" else [],
            x_mm=edge_mm + col_w / 2 + i * (col_w + gap),
            y_mm=9.5,
            width_mm=col_w,
            height_mm=15.5 if kind == "external" else 10.0,
            emphasis="warning" if kind == "external" else "normal",
            padding_mm=1.0,
        )
    mid = w_mm / 2
    d.add_box(
        "run",
        f"run: {groups['script']}",
        subtitle="@stx.session (recorded, no clew call)",
        x_mm=mid,
        y_mm=27.5,
        width_mm=62.0,
        height_mm=9.0,
        emphasis="primary",
        padding_mm=1.0,
    )
    out_x = mid - 18.0
    d.add_box(
        "out",
        os.path.basename(groups["target"]),
        subtitle="kept output",
        x_mm=out_x,
        y_mm=40.5,
        width_mm=40.0,
        height_mm=9.0,
        emphasis="success",
        padding_mm=1.0,
    )
    for i, path in enumerate(groups["dropped"]):
        did = f"drop{i}"
        d.add_box(
            did,
            os.path.basename(path),
            subtitle="dropped at level 1",
            x_mm=mid + 26.0 + i * 2.0,
            y_mm=40.5 - i * 2.0,
            width_mm=34.0,
            height_mm=9.0,
            emphasis="muted",
            padding_mm=1.0,
        )
        d.add_arrow("run", did, "top", "bottom", style="dashed", linewidth_mm=0.2)
    d.add_box(
        "claim",
        f"claim {claim_id}",
        subtitle="value read at row + column",
        x_mm=out_x,
        y_mm=51.5,
        width_mm=48.0,
        height_mm=9.0,
        emphasis="primary",
        padding_mm=1.0,
    )
    for kind in shown:
        d.add_arrow(kind, "run", "top", "bottom", linewidth_mm=0.2)
    d.add_arrow("run", "out", "top", "bottom", linewidth_mm=0.2)
    d.add_arrow("out", "claim", "top", "bottom", linewidth_mm=0.2)
    return d


def png_size_mm(path, dpi):
    """(width, height) in mm of a saved panel image at ``dpi``."""
    h_px, w_px = np.asarray(stx.io.load(path)).shape[:2]
    return (round(w_px / dpi * 25.4, 2), round(h_px / dpi * 25.4, 2))


# ---------------------------------------------------------------- panel B
#: Short tick labels for panel B, per material row of slice_counts.csv.
_SHORT = {RAW: "Archive", LEVEL_ROW[0]: "Level 0", LEVEL_ROW[1]: "Level 1"}


def draw_counts(ax_files, ax_mb, df):
    """Panel B: files and megabytes, archived run directory vs slice levels
    0 and 1 (log scale; one marker per material, annotated with its value;
    the slice tick labels carry their run count)."""
    rows = df[df["material"].isin(list(_SHORT))]
    labels = [
        _SHORT[m] if pd.isna(r) else f"{_SHORT[m]}\n({int(r)} run)"
        for m, r in zip(rows["material"], rows["runs"])
    ]
    xpos = list(range(len(rows)))
    for ax, col, ylabel in (
        (ax_files, "files", "Files"),
        (ax_mb, "megabytes", "Size (MB)"),
    ):
        vals = rows[col].astype(float).tolist()
        # Markers, not bars: a bar on a log axis needs an arbitrary baseline.
        lo = math.floor(math.log10(min(vals)))
        hi = math.ceil(math.log10(max(vals) * 1.5))
        ax.stx_line(xpos, vals, marker="o", linestyle="none", color="gray", id=col)
        ax.set_yscale("log")
        ax.set_ylim(10**lo, 10**hi)
        # Decades as plain numbers: a 10^k label sets k as a superscript at
        # 70 % of the tick size, which would print below 6 pt.
        decades = [10**k for k in range(lo, hi + 1)]
        ax.set_yticks(decades)
        ax.set_yticklabels([f"{d:g}" for d in decades])
        ax.set_xticks(xpos)
        ax.set_xticklabels(labels)
        ax.set_xyt(None, ylabel, None)
        for x, v in zip(xpos, vals):
            # Label beside the marker, not on it.
            ax.annotate(
                f"{v:g}",
                (x, v),
                xytext=(4, 0),
                textcoords="offset points",
                va="center",
                ha="left",
            )


def render_figure(groups, claim_id, df, cfg, panel_dir):
    """Panels A and B into ``panel_dir``, composed in mm into FIGURE_PATH.

    The saved figure is FIGURE_WIDTH_MM wide, the width the manuscript
    template includes it at, so it prints at 100 % and its SCITEX font sizes
    are the printed sizes. Panel A spans the figure; panel B sits below it."""
    fr.load_style("SCITEX", background="white")
    dpi = int(cfg.DPI)
    fig_w, lab = float(cfg.FIGURE_WIDTH_MM), float(cfg.LABEL_MM)
    # Panel A: figrecipe's Diagram, drawn in mm by ax.diagram, which sizes the
    # figure to the diagram and fills it with the axes, so a box drawn N mm
    # wide is N mm wide. (Diagram.render() alone draws on an axes inset by
    # Matplotlib's default subplot margins: the boxes shrink to ~78 % while
    # the text keeps its size.) Saved without a recipe: fr.compose replays a
    # recorded ax.diagram call by resizing the composed canvas to the diagram,
    # so panel A is composed from its image. Its width leaves room for the
    # label column, figrecipe's save margins (CROP_MARGIN_MM) and the white
    # margin of the composed figure (MARGIN_MM), which fit_to_width sets.
    a_w = fig_w - lab - 2 * float(cfg.CROP_MARGIN_MM) - 2 * float(cfg.MARGIN_MM)
    a_h = float(cfg.PANEL_A_HEIGHT_MM)
    path_a = os.path.join(panel_dir, "A_slice_graph.png")
    diagram = draw_slice(groups, claim_id, a_w, a_h, float(cfg.PANEL_A_EDGE_MM))
    fig_a, ax_a = fr.subplots(panel_labels=False)
    ax_a.diagram(diagram)
    errors = getattr(fig_a.fig, "_diagram_validation_errors", None)
    if errors:
        raise RuntimeError(f"panel A layout: {errors}")
    fr.add_figure_caption(fig_a, str(cfg.CAPTION_A))
    fr.save(fig_a, path_a, validate=False, save_recipe=False, dpi=dpi)
    size_a = png_size_mm(path_a, dpi)

    b_w, b_h = float(cfg.PANEL_B_AXES_MM[0]), float(cfg.PANEL_B_AXES_MM[1])
    fig_b, (ax_f, ax_m) = fr.subplots(
        ncols=2,
        axes_width_mm=b_w,
        axes_height_mm=b_h,
        panel_labels=False,
        constrained_layout=False,
    )
    draw_counts(ax_f, ax_m, df)
    path_b = os.path.join(panel_dir, "B_material_counts.png")
    fr.add_figure_caption(fig_b, str(cfg.CAPTION_B))
    fr.save(fig_b, path_b, validate=False, dpi=dpi)
    size_b = png_size_mm(path_b, dpi)

    # fr.compose, mm mode: each panel at its own rendered size, never rescaled;
    # LABEL_MM of room left of and above each panel for its panel label. The
    # composed figure is saved without a recipe: its panels keep their own.
    gap = float(cfg.GAP_MM)
    xy_a = (lab, lab)
    xy_b = (lab, lab + size_a[1] + gap + lab)
    fig, _ = fr.compose(
        sources={
            path_a: {"xy_mm": xy_a, "size_mm": size_a},
            path_b: {"xy_mm": xy_b, "size_mm": size_b},
        },
        canvas_size_mm=(lab + max(size_a[0], size_b[0]), xy_b[1] + size_b[1]),
        panel_labels=True,
        dpi=dpi,
    )
    fr.add_figure_caption(fig, str(cfg.CAPTION))
    stx.io.save(fit_to_width(render_rgb(fig, dpi), fig_w, dpi), FIGURE_PATH)


def render_rgb(fig, dpi):
    """The composed figure as an RGB pixel array, rendered in memory.

    The figure file is written ONCE, after cropping. Saving it and then
    re-reading it to crop made clew record the run's own output as one of its
    inputs, at an intermediate hash that no longer exists on disk, so the
    evidence bundle failed ``clew bundle verify`` on this file."""
    fig.set_dpi(dpi)
    fig.patch.set_facecolor("white")
    fig.canvas.draw()
    return np.asarray(fig.canvas.buffer_rgba())[..., :3].copy()


def content_box(rgb):
    """(top, bottom, left, right) of the non-white pixels, end-exclusive."""
    ink = (rgb < 255).any(axis=2)
    rows, cols = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    if rows.size == 0:
        raise RuntimeError("the rendered figure is blank")
    return rows[0], rows[-1] + 1, cols[0], cols[-1] + 1


def fit_to_width(rgb, width_mm, dpi):
    """Crop the rendered figure to its content with the white margin that makes
    it exactly ``width_mm`` wide; returns the image to save.

    Whitespace only, no rescale. The template scales every figure to its
    include width, so this is what makes LaTeX place it at 100 %. The margin
    is the same on all four sides; when the content and the width differ by an
    odd number of pixels the figure is one pixel narrower, so LaTeX enlarges it
    by at most 1/width_px and never shrinks a font. Fails if the content is
    wider than ``width_mm``."""
    want_px = round(width_mm / 25.4 * dpi)
    top, bottom, left, right = content_box(rgb)
    content = rgb[top:bottom, left:right]
    content_px = content.shape[1]
    if content_px > want_px:
        raise RuntimeError(
            f"Fig. 1 content is {content_px} px wide, more than the {want_px} px "
            f"({width_mm} mm at {dpi} dpi) the template includes it at"
        )
    margin = (want_px - content_px) // 2
    pad = ((margin, margin), (margin, margin), (0, 0))
    out = np.pad(content, pad, constant_values=255)
    w_px = out.shape[1]
    if not want_px - 1 <= w_px <= want_px:
        raise RuntimeError(f"Fig. 1 is {w_px} px wide, not {want_px} px")
    img = Image.fromarray(out)
    # stx.io.save writes a PIL image with a bare ``img.save(path)``; Pillow
    # merges an image's preset ``encoderinfo`` into those (empty) params, so
    # this keeps the figure's DPI and a near-lossless JPEG, as fr.save wrote it.
    img.encoderinfo = {"dpi": (dpi, dpi), "quality": 95, "subsampling": 0}
    return img


@stx.session
def main(
    CONFIG=stx.session.INJECTED,
    plt=stx.session.INJECTED,
    COLORS=stx.session.INJECTED,
    rngg=stx.session.INJECTED,
    logger=stx.session.INJECTED,
):
    """Draw Fig. 1 from the slice evidence files."""
    cfg = CONFIG.FIG1.FIG1
    claim_id = str(cfg.CLAIM_ID)
    sl1 = stx.io.load(os.path.join(EVIDENCE_DIR, "slice_l1.json"))
    df = stx.io.load(os.path.join(EVIDENCE_DIR, "slice_counts.csv"))
    if len(sl1["targets"]) != 1 or len(sl1["runs"]) != 1:
        raise RuntimeError("slice_l1.json is not a one-target, one-run slice")
    (sid,) = sl1["runs"]
    groups = slice_groups(sl1, sl1["run_scripts"][sid])

    # The panels are intermediates: they live in a temporary directory and
    # only the composed figure is kept.
    with tempfile.TemporaryDirectory() as panel_dir, fr.manuscript_mode():
        render_figure(groups, claim_id, df, cfg, panel_dir)
    logger.info(f"Fig. 1 written to {FIGURE_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# EOF
