#!/usr/bin/env python3
"""EXP-06: FigRecipe Data-Style Separation Test

Demonstrates that FigRecipe separates data from style:
restyling a figure preserves the underlying data hash.

Steps:
1. Create a simple dataset (sine wave + scatter)
2. Save figure using stx.io.save (auto-saves CSV via RecordingFigure)
3. Get hash of the CSV data
4. Restyle the same data (different colors, fonts, layout)
5. Save again (auto-saves new CSV)
6. Compare hashes -- they should be IDENTICAL
"""

import os
import sys
import types

# JAX workaround
os.environ["JAX_PLATFORMS"] = ""
jax_clusters = types.ModuleType("jax._src.clusters")


class _FakeClusterEnv:
    pass


jax_clusters.ClusterEnv = _FakeClusterEnv
sys.modules["jax._src.clusters"] = jax_clusters

import hashlib
import shutil
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import numpy as np
import pandas as pd

import scitex as stx

# Repo-root anchor SSoT. NEVER count parent directories -- see
# scripts/_shared/_paths.py for the rule and the incident behind it.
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
from _shared._paths import project_root  # noqa: E402

# The canonical output directory the manuscript's claims read
# (register_claims.py looks for <repo>/data/exp_06_figrecipe_separation/
# summary.json). This was `Path("data/exp_06_figrecipe_separation")` --
# cwd-relative, with no anchor at all -- so where the summary landed
# depended on where the operator happened to be standing.
OUTDIR = project_root(__file__) / "data" / "exp_06_figrecipe_separation"

# figrecipe resolves a RELATIVE save name under <script>_out/, so the name
# handed to stx.io.save must STAY relative: it is a save-name token that
# figrecipe anchors itself, not a filesystem path this script resolves.
# Making it absolute would send the panels to OUTDIR and break the
# <script>_out/ mirror this experiment hashes.
FIGRECIPE_SAVE_REL = "data/exp_06_figrecipe_separation"
SCRIPT_DIR = Path(__file__).resolve().parent
FIGRECIPE_OUTDIR = (
    SCRIPT_DIR / "exp_06_figrecipe_separation_out" / FIGRECIPE_SAVE_REL
)


def sha256_file(path):
    """Compute SHA-256 hash of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def create_data():
    """Create reproducible test datasets."""
    np.random.seed(42)
    x_line = np.linspace(0, 4 * np.pi, 200)
    y_line = np.sin(x_line) + 0.3 * np.sin(3 * x_line)

    x_scatter = np.random.uniform(0, 4 * np.pi, 50)
    y_scatter = np.sin(x_scatter) + np.random.normal(0, 0.2, 50)

    return x_line, y_line, x_scatter, y_scatter


def plot_style_a(x_line, y_line, x_scatter, y_scatter, save_path):
    """Style A: blue line, red scatter, default font, white background."""
    fig, axes = stx.plt.subplots(
        1, 2, figsize=(10, 4), margin_left_mm=15, margin_bottom_mm=12
    )

    axes[0].plot(x_line, y_line, color="#1f77b4", linewidth=2, label="signal")
    axes[0].set_xyt("Time (s)", "Amplitude", "Style A: Line Plot")

    axes[1].scatter(
        x_scatter, y_scatter, color="#d62728", s=30, alpha=0.7, label="observations"
    )
    axes[1].set_xyt("Time (s)", "Amplitude", "Style A: Scatter Plot")

    fig.suptitle("Style A -- Default Theme", fontsize=14)
    stx.io.save(fig, save_path, verbose=True)
    stx.plt.close(fig)


def plot_style_b(x_line, y_line, x_scatter, y_scatter, save_path):
    """Style B: green line, purple scatter, different layout."""
    fig, axes = stx.plt.subplots(
        1, 2, figsize=(12, 5), margin_left_mm=15, margin_bottom_mm=12
    )

    axes[0].plot(
        x_line, y_line, color="#2ca02c", linewidth=3, linestyle="--", label="signal"
    )
    axes[0].set_xyt("Time (s)", "Amplitude", "Style B: Line Plot")

    axes[1].scatter(
        x_scatter,
        y_scatter,
        color="#9467bd",
        s=60,
        alpha=0.9,
        marker="^",
        label="observations",
    )
    axes[1].set_xyt("Time (s)", "Amplitude", "Style B: Scatter Plot")

    fig.suptitle("Style B -- Alternate Theme", fontsize=16, fontweight="bold")
    stx.io.save(fig, save_path, verbose=True)
    stx.plt.close(fig)


def plot_style_c(x_line, y_line, x_scatter, y_scatter, save_path):
    """Style C: dark background, orange line, cyan scatter."""
    fig, axes = stx.plt.subplots(
        1, 2, figsize=(11, 4.5), margin_left_mm=15, margin_bottom_mm=12
    )

    axes[0].plot(x_line, y_line, color="#ff7f0e", linewidth=1.5, label="signal")
    axes[0].set_xyt("Time (s)", "Amplitude", "Style C: Line Plot")

    axes[1].scatter(
        x_scatter,
        y_scatter,
        color="#17becf",
        s=45,
        alpha=0.8,
        marker="D",
        label="observations",
    )
    axes[1].set_xyt("Time (s)", "Amplitude", "Style C: Scatter Plot")

    fig.suptitle("Style C -- Dark Theme", fontsize=13)
    stx.io.save(fig, save_path, verbose=True)
    stx.plt.close(fig)


def create_comparison_figure(results, final_outdir):
    """Create side-by-side comparison of all styles."""
    from PIL import Image

    images = []
    for name in results:
        img_path = results[name]["png_path"]
        if os.path.exists(img_path):
            images.append(Image.open(img_path))

    if len(images) < 2:
        print("WARNING: Not enough images for comparison")
        return

    # Stack vertically
    max_w = max(img.width for img in images)
    total_h = sum(img.height for img in images) + 40 * len(images)

    comparison = Image.new("RGB", (max_w, total_h), "white")
    y_offset = 0
    for img in images:
        comparison.paste(img, (0, y_offset))
        y_offset += img.height + 40

    comp_path = final_outdir / "comparison_all_styles.png"
    comparison.save(comp_path, dpi=(300, 300))
    print(f"Saved comparison figure: {comp_path}")


def main():
    # Clean up previous runs
    if FIGRECIPE_OUTDIR.exists():
        shutil.rmtree(FIGRECIPE_OUTDIR)

    # Create output directory
    final_outdir = OUTDIR
    final_outdir.mkdir(parents=True, exist_ok=True)

    # Generate data
    x_line, y_line, x_scatter, y_scatter = create_data()

    # --- Plot with 3 different styles ---
    styles = {
        "style_a": plot_style_a,
        "style_b": plot_style_b,
        "style_c": plot_style_c,
    }

    results = {}
    for style_name, plot_fn in styles.items():
        save_name = f"{FIGRECIPE_SAVE_REL}/{style_name}"
        plot_fn(x_line, y_line, x_scatter, y_scatter, f"{save_name}.png")

        # Find the CSV produced by figrecipe (saved in <script>_out/ dir)
        csv_path = FIGRECIPE_OUTDIR / f"{style_name}.csv"
        png_path = FIGRECIPE_OUTDIR / f"{style_name}.png"

        if csv_path.exists():
            csv_hash = sha256_file(csv_path)
            csv_size = csv_path.stat().st_size
        else:
            csv_hash = "FILE_NOT_FOUND"
            csv_size = 0

        results[style_name] = {
            "csv_hash": csv_hash,
            "csv_size": csv_size,
            "csv_path": str(csv_path),
            "png_path": str(
                png_path if png_path.exists() else final_outdir / f"{style_name}.png"
            ),
        }

        print(f"\n{'=' * 60}")
        print(f"  {style_name}: CSV hash = {csv_hash[:16]}...")
        print(f"  CSV size = {csv_size} bytes")
        print(f"  CSV path = {csv_path}")
        print(f"{'=' * 60}")

    # --- Hash comparison ---
    print("\n" + "=" * 70)
    print("  HASH COMPARISON TABLE")
    print("=" * 70)
    print(f"  {'Style':<12} {'CSV Hash (SHA-256)':<66} {'Size':>8}")
    print(f"  {'-' * 12} {'-' * 66} {'-' * 8}")

    hashes = []
    for name, info in results.items():
        h = info["csv_hash"]
        hashes.append(h)
        print(f"  {name:<12} {h:<66} {info['csv_size']:>8}")

    print(
        f"\n  All hashes identical: {len(set(hashes)) == 1 and hashes[0] != 'FILE_NOT_FOUND'}"
    )

    if len(set(hashes)) == 1 and hashes[0] != "FILE_NOT_FOUND":
        verdict = "PASS"
        msg = f"Data hash preserved across {len(styles)} style changes"
    else:
        verdict = "INVESTIGATE"
        msg = "Hashes differ -- checking if data content is equivalent"

    print(f"\n  Verdict: {verdict}")
    print(f"  Summary: {msg}")

    # --- If hashes differ, check data content equivalence ---
    if len(set(hashes)) > 1:
        print("\n  Checking data content equivalence...")
        csv_contents = {}
        for name, info in results.items():
            if os.path.exists(info["csv_path"]):
                df = stx.io.load(info["csv_path"])
                csv_contents[name] = df
                print(f"  {name}: shape={df.shape}, columns={list(df.columns)}")

        # Compare numeric values (not metadata like timestamps)
        if len(csv_contents) >= 2:
            names = list(csv_contents.keys())
            all_equal = True
            for i in range(1, len(names)):
                df1 = csv_contents[names[0]]
                df2 = csv_contents[names[i]]
                if df1.shape == df2.shape:
                    num_cols_1 = df1.select_dtypes(include=[np.number]).columns
                    num_cols_2 = df2.select_dtypes(include=[np.number]).columns
                    if set(num_cols_1) == set(num_cols_2):
                        vals_equal = np.allclose(
                            df1[num_cols_1].values,
                            df2[num_cols_2].values,
                            equal_nan=True,
                        )
                        print(
                            f"  {names[0]} vs {names[i]}: numeric values equal = {vals_equal}"
                        )
                        if not vals_equal:
                            all_equal = False
                    else:
                        print(f"  {names[0]} vs {names[i]}: different numeric columns")
                        all_equal = False
                else:
                    print(
                        f"  {names[0]} vs {names[i]}: different shapes {df1.shape} vs {df2.shape}"
                    )
                    all_equal = False

            if all_equal:
                verdict = "PASS (content-equivalent)"
                msg = (
                    f"Data content preserved across {len(styles)} style changes"
                    " (hashes differ due to metadata/ordering)"
                )
                print(f"\n  Updated verdict: {verdict}")
                print(f"  Updated summary: {msg}")

    # --- Create comparison figure ---
    try:
        create_comparison_figure(results, final_outdir)
    except Exception as e:
        print(f"WARNING: Could not create comparison figure: {e}")

    # --- Copy results to output directory ---
    for style_name in results:
        for ext in [".csv", ".png", ".yaml", ".json"]:
            src = FIGRECIPE_OUTDIR / f"{style_name}{ext}"
            if src.exists():
                dst = final_outdir / f"{style_name}{ext}"
                shutil.copy2(src, dst)

    # --- Save summary ---
    summary = {
        "experiment": "EXP-06: FigRecipe Data-Style Separation",
        "description": "Demonstrates that restyling a figure preserves underlying data",
        "num_styles": len(styles),
        "styles": list(styles.keys()),
        "results": {
            name: {"csv_hash": info["csv_hash"], "csv_size": info["csv_size"]}
            for name, info in results.items()
        },
        "all_hashes_identical": len(set(hashes)) == 1 and hashes[0] != "FILE_NOT_FOUND",
        "verdict": verdict,
        "summary": msg,
    }

    summary_path = final_outdir / "summary.json"
    stx.io.save(summary, str(summary_path))
    print(f"\nSaved summary: {summary_path}")

    # --- Save summary table as CSV ---
    table_data = []
    for name, info in results.items():
        table_data.append(
            {
                "style": name,
                "csv_hash_sha256": info["csv_hash"],
                "csv_size_bytes": info["csv_size"],
            }
        )
    df_table = pd.DataFrame(table_data)
    table_path = final_outdir / "hash_comparison_table.csv"
    stx.io.save(df_table, str(table_path))
    print(f"Saved hash comparison table: {table_path}")

    print(f"\n{'=' * 70}")
    print("  EXP-06 COMPLETE")
    print(f"  Verdict: {verdict}")
    print(f"  Summary: {msg}")
    print(f"  Output:  {final_outdir}")
    print(f"{'=' * 70}")

    return 0 if "PASS" in verdict else 1


if __name__ == "__main__":
    sys.exit(main())
