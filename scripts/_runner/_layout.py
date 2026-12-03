"""Fixed paths: in-container layout and the host's neutral staging area.

Leak hygiene: bind SOURCE paths are visible to the agent through
/proc/self/mountinfo, so every bind source lives under a neutrally named
staging dir keyed by a random run id (never a capsule id, never this repo's
name), and the in-container targets are generic (/work/project, /out).
"""

from __future__ import annotations

import os
from pathlib import Path

PKG_DIR = Path(__file__).resolve().parent
CONTAINER_DIR = PKG_DIR / "container"
ARMS_FILE = PKG_DIR / "arms.yaml"
#: The solver image recipe + lock live in scripts/solver_image (one image for
#: every runner and every arm); image.lock.json pins the built image.
SOLVER_IMAGE_DIR = PKG_DIR.parent / "solver_image"
LOCK_FILE = SOLVER_IMAGE_DIR / "agent-lock.txt"
IMAGE_MANIFEST = SOLVER_IMAGE_DIR / "image.lock.json"

# --- in-container paths (identical for every run: Hermes profiles and Clew
# stores hold absolute paths, so these must never vary) ---------------------
C_PROJECT = "/work/project"
C_TASK_DIR = "/work/task"
C_QUERY = C_TASK_DIR + "/query.txt"
C_BIN = "/work/bin"
C_OUT = "/out"
C_HOME = "/home/agent"
C_HERMES_HOME = C_HOME + "/.hermes"
C_PG_SOCKET_DIR = "/run/stxpg"
AGENT_VENV = "/opt/venv-agent"

# --- host side --------------------------------------------------------------
#: Neutral staging root; per-run dirs below it are named by a random run id.
STAGE_ROOT = Path(
    os.environ.get("SCITEX_RUNNER_STAGE", Path.home() / ".cache" / "stx-oneshot")
)
#: Hermes profile seed cache (one per image), mounted at C_HERMES_HOME.
SEED_ROOT = STAGE_ROOT / "_seed"

#: Private Postgres (never the fleet store fleet-store-host).
PG_SOCKET_DIR = os.environ.get("SCITEX_RUNNER_PG_SOCKET", "/run/user/1000/stxpg")
PG_PORT = int(os.environ.get("SCITEX_RUNNER_PG_PORT", "55999"))
PG_USER = os.environ.get("SCITEX_RUNNER_PG_USER", "ywatanabe")
FORBIDDEN_PG_PORTS = {55432}  # stx-allow: STX-NL001 (port; fleet-store-host fleet store)

SECRETS_FILE = Path.home() / ".bash.d/secrets/000_ENV/api_keys/10_llm_opencode.src"
