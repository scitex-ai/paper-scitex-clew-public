"""Host layout of the SAC solver driver — everything private and neutrally named.

Paths that a solver container can see (bind sources in mountinfo, the SAC
installation SAC binds in, the SIF) live under ROOT, whose name carries no
repo / capsule / dataset name. SAC's own state (specs, runtime homes, the
lifecycle store) is redirected away from the fleet's ~/.scitex and the
fleet store:

* SCITEX_DIR                         -> STATE        (spec + home roots)
* SCITEX_AGENT_CONTAINER_RUNTIME_DIR -> STATE/agent-container/runtime
* SCITEX_STORE_DSN (SAC's process)   -> the PRIVATE Postgres, db SAC_STATE_DB
* SCITEX_DEV_KNOB_STATE              -> KNOB_STATE (see _driver.disable_host_skills)
"""

from __future__ import annotations

import getpass
import os
from pathlib import Path

from scripts._runner._layout import PG_PORT, PG_SOCKET_DIR, PG_USER

ROOT = Path(
    os.environ.get(
        "SCITEX_SAC_RUNNER_ROOT", f"/scratch/{getpass.getuser()}/stx-oneshot-sac"
    )
)
SAC_VENV = Path(os.environ.get("SCITEX_SAC_RUNNER_VENV", ROOT / "sac-venv"))
SAC_BIN = SAC_VENV / "bin" / "sac"
SAC_PY = SAC_VENV / "bin" / "python"
#: The SAC release every solver run uses (the venv must carry exactly it).
SAC_VERSION = "0.40.1"
STATE = ROOT / "state"
AGENTS_DIR = STATE / "agent-container" / "agents"
RUNTIME_DIR = STATE / "agent-container" / "runtime"
KNOB_STATE = STATE / "knob-state.json"
RUNS = ROOT / "runs"
#: SAC's per-run sealed layers (spec.sandbox.run.root): overlay, $HOME,
#: /tmp, /uvwork and SAC's out/ (outcome.json, egress logs).
SANDBOX_ROOT = ROOT / "sac-runs"
#: The model-key pool. spec.sandbox admits ONE key per run, so the driver
#: spreads runs over the pool by run id instead of handing Hermes all six.
MODEL_KEYS = tuple(f"OPENCODE_GO_API_KEY_{i:02d}" for i in range(3, 9))
#: The ONLY variables of the launching shell that reach ``sac`` (values read
#: by name; the rest of the operator's environment — tokens, fleet DSNs,
#: APPTAINER_* binds — never does).
PASSTHROUGH_ENV = ("HOME", "USER", "LOGNAME", "LANG", "TERM", "HOSTNAME", "XDG_RUNTIME_DIR")
SAC_STATE_DB = "sac_pscl_state"
#: Agent names: own prefix (never a fleet name) + a random run id; no arm label.
NAME_PREFIX = "pscl-solver-"
#: SAC's own per-agent scratch root (apptainer --workdir + /uvwork binds).
SAC_SCRATCH = Path("/scratch/sac/agents")
#: Deliberately absent: SAC then skips its quota-cache bind (a /home file).
NO_QUOTA_CACHE = STATE / "no-quota-cache.json"


def model_key_for(run_id: str) -> str:
    """The one model key of a run (stable per run id)."""
    import hashlib

    digest = int(hashlib.sha256(run_id.encode()).hexdigest(), 16)
    return MODEL_KEYS[digest % len(MODEL_KEYS)]


def sac_env(base: dict | None = None) -> dict[str, str]:
    """Environment for every ``sac`` invocation of the driver.

    Built from an explicit allowlist (:data:`PASSTHROUGH_ENV`), never by
    copying ``os.environ``. The caller adds the run's ONE model key by name.
    """
    src = os.environ if base is None else base
    env = {k: src[k] for k in PASSTHROUGH_ENV if src.get(k)}
    env.setdefault("LANG", "C.UTF-8")
    env.update(
        {
            "SCITEX_DIR": str(STATE),
            "SCITEX_AGENT_CONTAINER_RUNTIME_DIR": str(RUNTIME_DIR),
            "SCITEX_DEV_KNOB_STATE": str(KNOB_STATE),
            "SAC_QUOTA_CACHE_HOST_PATH": str(NO_QUOTA_CACHE),
            "SCITEX_STORE_DSN": (
                f"postgresql://:{PG_PORT}/{SAC_STATE_DB}?host={PG_SOCKET_DIR}"
                f"&user={PG_USER}"
            ),
            "PATH": f"{SAC_VENV / 'bin'}:/usr/local/bin:/usr/bin:/bin",
        }
    )
    return env
