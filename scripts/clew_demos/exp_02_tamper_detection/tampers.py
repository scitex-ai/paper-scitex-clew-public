#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-27 (ywatanabe)"
# File: scripts/exp_02_tamper_detection/tampers.py

"""Tamper functions: each takes a session_dir and applies one modification."""

import json
import os

import numpy as np
import pandas as pd


def tamper_data_1byte(session_dir):
    """Flip 1 byte in the raw_data.npy file."""
    npy_path = os.path.join(session_dir, "raw_data.npy")
    if not os.path.exists(npy_path):
        return False, "raw_data.npy not found"
    with open(npy_path, "r+b") as f:
        f.seek(200)
        original = f.read(1)
        f.seek(200)
        f.write(bytes([(original[0] ^ 0xFF)]))
    return True, "flipped 1 byte at offset 200 in raw_data.npy"


def tamper_data_1value(session_dir):
    """Change 1 numeric value in processed_data.csv."""
    csv_path = os.path.join(session_dir, "processed_data.csv")
    if not os.path.exists(csv_path):
        return False, "processed_data.csv not found"
    df = pd.read_csv(csv_path)
    original_val = df.iloc[0, 0]
    df.iloc[0, 0] = original_val + 999.999
    df.to_csv(csv_path, index=False)
    return True, (
        f"changed processed_data.csv[0,0] from "
        f"{original_val:.4f} to {original_val + 999.999:.4f}"
    )


def tamper_swap_file(session_dir):
    """Replace raw_data.csv with a completely different file."""
    csv_path = os.path.join(session_dir, "raw_data.csv")
    if not os.path.exists(csv_path):
        return False, "raw_data.csv not found"
    fake_df = pd.DataFrame(np.zeros((50, 3)), columns=["a", "b", "c"])
    fake_df.to_csv(csv_path, index=False)
    return True, "replaced raw_data.csv with 50x3 zeros"


def tamper_code_modify(session_dir):
    """Modify summary.json to simulate code-change altering output."""
    json_path = os.path.join(session_dir, "summary.json")
    if not os.path.exists(json_path):
        return False, "summary.json not found"
    with open(json_path, "r") as f:
        data = json.load(f)
    data["code_version"] = "TAMPERED_v2"
    data["mean"] = data["mean"] + 0.001
    with open(json_path, "w") as f:
        json.dump(data, f, indent=2)
    return True, "modified summary.json (simulating code change)"


def tamper_seed_change(session_dir):
    """Modify the seed metadata in summary.json."""
    json_path = os.path.join(session_dir, "summary.json")
    if not os.path.exists(json_path):
        return False, "summary.json not found"
    with open(json_path, "r") as f:
        data = json.load(f)
    data["seed"] = 99999
    with open(json_path, "w") as f:
        json.dump(data, f, indent=2)
    return True, "changed seed in summary.json from 42 to 99999"


def tamper_env_version(session_dir):
    """Append bytes to figure to simulate env version difference."""
    png_path = os.path.join(session_dir, "results_figure.png")
    if not os.path.exists(png_path):
        return False, "results_figure.png not found"
    with open(png_path, "ab") as f:
        f.write(b"\x00" * 16)
    return True, "appended 16 bytes to results_figure.png"


def no_tamper(session_dir):
    """Do nothing -- test false positive rate."""
    return True, "no modification applied (false positive test)"


TAMPER_TYPES = {
    "data_1byte": tamper_data_1byte,
    "data_1value": tamper_data_1value,
    "swap_file": tamper_swap_file,
    "code_modify": tamper_code_modify,
    "seed_change": tamper_seed_change,
    "env_version": tamper_env_version,
    "no_tamper": no_tamper,
}

# EOF
