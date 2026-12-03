#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-27 (ywatanabe)"
# File: scripts/exp_09_clew_levels/templates.py

"""Pipeline script templates for the 3-step experiment."""

from .helpers import JAX_FIX_PREAMBLE

STEP1_GENERATE = (
    JAX_FIX_PREAMBLE
    + r"""
import numpy as np
import scitex as stx

@stx.session
def main(
    n_samples=200,
    seed=42,
    CONFIG=stx.INJECTED,
    plt=stx.INJECTED,
    logger=stx.INJECTED,
):
    rng = np.random.default_rng(seed)
    x = np.linspace(0, 4 * np.pi, n_samples)
    y = np.sin(x) + 0.3 * rng.standard_normal(n_samples)
    noise = rng.standard_normal(n_samples)
    data = np.column_stack([x, y, noise])
    stx.io.save(data, "raw_data.npy")
    return 0

if __name__ == "__main__":
    main()
"""
)

STEP2_PROCESS = (
    JAX_FIX_PREAMBLE
    + r"""
import json
import numpy as np
import pandas as pd
import scitex as stx

@stx.session
def main(
    input_path="{input_path}",
    CONFIG=stx.INJECTED,
    plt=stx.INJECTED,
    logger=stx.INJECTED,
):
    data = np.load(input_path)
    x, y, noise = data[:, 0], data[:, 1], data[:, 2]
    window = 15
    y_smooth = np.convolve(y, np.ones(window)/window, mode='valid')
    x_smooth = x[:len(y_smooth)]
    stats = {{
        "mean_y": float(np.mean(y)),
        "std_y": float(np.std(y)),
        "snr": float(np.mean(y**2) / np.mean(noise**2)),
        "n_samples": len(y),
    }}
    df = pd.DataFrame({{"x": x_smooth, "y_smooth": y_smooth}})
    stx.io.save(df, "processed_data.csv")
    stx.io.save(stats, "stats.json")
    return 0

if __name__ == "__main__":
    main()
"""
)

STEP3_VISUALIZE = (
    JAX_FIX_PREAMBLE
    + r"""
import numpy as np
import pandas as pd
import scitex as stx

@stx.session
def main(
    raw_path="{raw_path}",
    processed_path="{processed_path}",
    CONFIG=stx.INJECTED,
    plt=stx.INJECTED,
    logger=stx.INJECTED,
):
    raw = np.load(raw_path)
    df = pd.read_csv(processed_path)
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.scatter(raw[:, 0], raw[:, 1], alpha=0.3, s=10, label="Raw data", color="#4ECDC4")
    ax.plot(df["x"], df["y_smooth"], color="#FF6B6B", linewidth=2, label="Smoothed")
    ax.set_xlabel("x")
    ax.set_ylabel("y")
    ax.set_title("Signal Processing Pipeline")
    ax.legend()
    fig.tight_layout()
    stx.io.save(fig, "pipeline_output.png")
    plt.close(fig)
    return 0

if __name__ == "__main__":
    main()
"""
)


# EOF
