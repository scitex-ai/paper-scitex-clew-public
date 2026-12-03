#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-27 (ywatanabe)"
# File: scripts/exp_02_tamper_detection/jax_fix.py

"""JAX / TensorFlow circular import workaround (jax 0.7.1)."""

import os
import sys
import types

os.environ["JAX_PLATFORMS"] = ""
os.environ["TF_CPP_MIN_LOG_LEVEL"] = "3"
_jc = types.ModuleType("jax._src.clusters")


class _FC:
    pass


_jc.ClusterEnv = _FC
sys.modules["jax._src.clusters"] = _jc

# Preamble string injected into subprocess scripts
JAX_FIX_PREAMBLE = """
import os, sys, types
os.environ['JAX_PLATFORMS'] = ''
os.environ['TF_CPP_MIN_LOG_LEVEL'] = '3'
_jc = types.ModuleType('jax._src.clusters')
class _FC:
    pass
_jc.ClusterEnv = _FC
sys.modules['jax._src.clusters'] = _jc
"""

# EOF
