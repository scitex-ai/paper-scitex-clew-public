"""Every SAC spec field the emitter does not decide, written explicitly.

SAC's red-start ruling (2026-07-21; enforced by the pinned SAC 0.39.3,
``scitex_agent_container.config._explicit_validation``) makes an OMITTED
spec field a load error: ``sac agents check`` / ``sac agents start`` refuse
a spec that leaves any field to a hidden default. The cohort emitter only
decides the fields that matter to the experiment (binds, runtime, model,
skills, prompt, ...); this table writes the rest at SAC's current default
values, which is exactly the remedy SAC's own error prints ("paste-ready
block, values = current defaults, behaviour unchanged").

The table is authored here, not read from the installed SAC at emit time:
the emitted spec must not change silently when SAC's defaults do. When a
SAC upgrade adds a required field, ``TestLiveSacAgentsCheck`` fails and
names it; add it here.

``fill_explicit_fields`` never overrides a value the emitter set — it only
fills keys that are absent, recursing into nested mappings.
"""

from __future__ import annotations

import copy
from typing import Any

#: SAC 0.39.3 defaults for the spec fields the emitter leaves undecided
#: (``sac agents check`` paste-ready block, health.method as SAC prescribes).
SAC_EXPLICIT_DEFAULTS: dict[str, Any] = {
    "harness": "anthropic",
    "python-venv": "",
    "startup_commands": [],
    "listen": [],
    "extensions": {},
    "mcp_servers": {},
    "user": "",
    "to_home": "./to_home",
    "container": {
        "image": "scitex-agent-container:latest",
        "volumes": [],
        "network": "host",
        "mount_host_claude": False,
    },
    "health": {"timeout": 5, "method": "sdk-alive"},
    "watchdog": {
        "enabled": False,
        "interval": 1.5,
        "responses": {"y_n": "1", "y_y_n": "2", "waiting": "/speak-and-call"},
    },
    "restart": {
        "backoff": {"initial": 30, "max": 300, "multiplier": 2},
        "prune_on_stop": False,
    },
    "autonomous": {"idle_kick_after_s": 120},
    "apptainer": {
        "raw_args": [],
        "post": "",
        "environment": {},
        "def_file": "",
        "nv": False,
        "rocm": False,
        "overlay": "",
        "overlay_size": "",
        "overlay_create_if_missing": True,
        "tmpfs_size": "2G",
        "fakeroot": False,
        "jail": False,
        "nested_build": False,
    },
    "hooks": {
        "pre_start": [],
        "post_start": [],
        "pre_stop": [],
        "post_stop": [],
        "on_compact": [],
        "on_restart": [],
        "on_diff": [],
    },
    "a2a": {"host": "127.0.0.1"},
    "comms": {
        "outbound": {"siblings": "allow", "parent": "allow"},
        "inbound": {"siblings": "allow", "parent": "allow"},
        "a2a": {"listen": True},
    },
    "lineage": {"group": "", "may_spawn": True},
    "claude": {
        "channels": [],
        "raw_options": {},
        "continue_max_age_minutes": None,
        "resume_id": "",
        "auto_accept": True,
        "account": "",
        "credentials_file": "",
        "credentials_files": [],
        "provider": None,
    },
}


def fill_explicit_fields(
    spec_body: dict[str, Any], defaults: dict[str, Any] = SAC_EXPLICIT_DEFAULTS
) -> dict[str, Any]:
    """Fill every key of ``defaults`` absent from ``spec_body`` (in place).

    A key the emitter set — even to ``None`` or an empty value — is kept.
    Nested mappings are filled recursively; returns ``spec_body``.
    """
    for key, default in defaults.items():
        if key not in spec_body:
            spec_body[key] = copy.deepcopy(default)
        elif isinstance(default, dict) and isinstance(spec_body[key], dict):
            fill_explicit_fields(spec_body[key], default)
    return spec_body
