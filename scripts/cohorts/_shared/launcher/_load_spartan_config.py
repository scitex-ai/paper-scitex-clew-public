#!/usr/bin/env python3
"""Load config/SPARTAN.yaml via @stx.session, resolve per-cohort fields, emit shell exports.

The Spartan bash launcher fleet (spartan_preamble.sh,
spartan_one_capsule.sh, spartan_array.sbatch, spartan_submit_array.sh)
needs a handful of persistent paths that USED TO BE hardcoded inline
as `/data/scratch/projects/punim0264/$USER/...` defaults.

Operator 2026-06-09 (msg 1463 + 1473 + 1475):
  - "scitex 使ってくださいね" — this helper MUST use scitex.session;
    NO stdlib + PyYAML reimplementation.
  - "fallback はダメです、事故のもと" — NO fallback. If something can't
    be resolved (missing key, missing venv, scratch path, unknown
    placeholder, etc.) FAIL LOUD. Silent fallback caused the cohort-A v2
    results loss to /data/scratch.
  - "~/proj/<project>/.venv じゃないの普通に" — the canonical Python on
    Spartan IS the repo's own .venv at ${ROOT}/.venv/bin/python; the bash
    wrappers invoke us via that absolute path, no `command -v python3`
    lookup, no `~/.env-3.11/bin/python` shim.

Operator 2026-06-09 (msg 1491, refining the above):
  - Wrap the entry point with `@stx.session(archive_format="tar.gz")`.
    The decorator's per-call `RUNNING/<id>/ -> FINISHED_SUCCESS/<id>/`
    session dir is INTENTIONAL audit-trail design, not a side-effect to
    suppress. `archive_format="tar.gz"` compresses each session dir to
    a single inode (`FINISHED_SUCCESS/<id>.tar.gz`) so 49+ sbatch tasks
    don't bloat the filesystem. scitex_logging.Tee preserves stdout to
    fd 1 so the bash-side `eval "$(python helper.py --cohort A)"`
    pattern still works untouched.

The @stx.session decorator injects `CONFIG` (a DotDict built from
scitex_io.load_configs over ./config/*.yaml). SPARTAN.yaml lives at
${ROOT}/config/SPARTAN.yaml; we chdir to ${ROOT} in __main__ so the
CWD-relative `./config` lookup resolves correctly regardless of where
the bash wrapper was sitting when it invoked us.

The f"...{user}..." templates remain as LITERAL strings on the DotDict
(matching the PATH.yaml idiom proven by
scripts/cohorts/_shared/prompts/CLEW_EVAL_ADAPTER.md's
`eval(CONFIG.PATH.METRICS_CSV)` convention). The helper does the eval
in a fixed scope (`user=<resolved>`) and refuses placeholders other
than {user}.

Usage (from bash, near the top of each wrapper):

    PYBIN="${ROOT}/.venv/bin/python"
    HELPER="${ROOT}/scripts/cohorts/_shared/launcher/_load_spartan_config.py"
    eval "$(${PYBIN} "${HELPER}" --cohort A)"

Exports (single-quoted, safe to `eval` under bash set -u):
    CLEW_PUNIM_ROOT          persistent GPFS project root
    CLEW_RUNS_DIR            <PUNIM_ROOT>/runs
    CLEW_SCITEX_HOME         <PUNIM_ROOT>/.scitex
    CLEW_SUPERVISOR_PATH     vLLM supervisor entry on GPU node
    CLEW_WORKDIR_EXAMPLE     per-cohort /workdir-example bind source
    CLEW_SLURM_LOG_DIR       per-cohort dir for slurm/cap-%a.{out,err}

Audit trail (gitignored — repo-level `**/_out/` + `**/*_out/` cover this):

    scripts/cohorts/_shared/launcher/_load_spartan_config_out/
        FINISHED_SUCCESS/<session-id>.tar.gz   ← one inode per call

Each invocation produces exactly one tar.gz under FINISHED_SUCCESS/;
49 sbatch tasks → 49 tar.gz files (not 49*N inodes of session metadata).

No override knobs. If the operator wants a different path, they edit
config/SPARTAN.yaml — single source of truth, no env-var side channel.
"""

from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path
from typing import Any

import scitex_session as stx_session
from scitex_session import INJECTED

# Repo-root anchor SSoT. NEVER count parent directories -- see
# scripts/_shared/_paths.py for the rule and the incident behind it.
# This block sits BELOW the import block on purpose: it mutates sys.path,
# so only the ONE import that depends on it may follow it (and that one
# import carries the E402 suppression). Splicing this block into the
# middle of the import block would push every later import below runtime
# code, which is an E402 regression.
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
from _shared._paths import project_root as _project_root  # noqa: E402


COHORTS = {"A", "B", "C"}
SCRATCH_PREFIX = "/data/scratch/"


def _repo_root() -> Path:
    """Resolve repo root.

    `$PAPER_SCITEX_CLEW_ROOT` env wins (mirrors spartan_aggregate.py),
    then we fall back to walking up from this file's location
    (scripts/cohorts/_shared/launcher/ → repo root is 4 levels up).

    Guard: scitex_config's autoloaded `.env` parser reads
    ``PAPER_SCITEX_CLEW_ROOT="$(pwd)"`` from the repo's ``.env`` as a
    LITERAL string (no shell expansion), so the process env can end up
    containing the unhelpful string ``"$(pwd)"``. We treat any env
    value that doesn't resolve to an existing directory as garbage and
    fall through to the file-relative walk.
    """
    env = os.environ.get("PAPER_SCITEX_CLEW_ROOT")
    if env and Path(env).is_dir():
        return Path(env)
    # Marker search, NEVER a parent count (was `parents[4]`).
    return _project_root(__file__)


def _spartan_namespace_from_config(cfg: Any, *, source: str) -> Any:
    """Extract the SPARTAN.SPARTAN inner mapping from a loaded CONFIG.

    `cfg` is a DotDict (from scitex_io.load_configs / @stx.session's
    CONFIG injection). load_configs nests by (filename stem, inner
    YAML key); SPARTAN.yaml with top-level `SPARTAN:` lands at
    cfg.SPARTAN.SPARTAN.<KEY>.
    """
    try:
        outer = cfg.SPARTAN
    except AttributeError as exc:
        raise KeyError(
            f"SPARTAN namespace missing from CONFIG (loaded from {source}). "
            "scitex_io.load_configs returned a DotDict without a SPARTAN "
            "entry. Check ./config/SPARTAN.yaml exists and is well-formed."
        ) from exc
    try:
        inner = outer.SPARTAN
    except AttributeError as exc:
        raise KeyError(
            f"SPARTAN.yaml (loaded from {source}) is missing its top-level "
            "`SPARTAN:` mapping (loader expects the same shape PATH.yaml "
            "uses — outer filename stem wraps an inner namespace key)."
        ) from exc
    return inner


def _interpolate(raw: Any, *, user: str, key_label: str) -> str:
    """Resolve a single raw YAML value to a final string.

    PATH.yaml-style f-string templates land on the DotDict as the LITERAL
    text `'f"…"'`. Plain strings come through unchanged. We do NOT use
    Python's `eval` on arbitrary YAML payloads — only the `f"..."` /
    `f'...'` literal form is honoured, and the only placeholder accepted
    is `{user}`. Anything else FAILS LOUD (per operator's "no fallback").
    """
    if not isinstance(raw, str):
        raise TypeError(
            f"SPARTAN.{key_label} resolved to non-string ({type(raw).__name__}): "
            f"{raw!r}. Expected a YAML scalar string."
        )
    if raw.startswith('f"') and raw.endswith('"'):
        body = raw[2:-1]
    elif raw.startswith("f'") and raw.endswith("'"):
        body = raw[2:-1]
    else:
        body = raw
    try:
        return body.format(user=user)
    except KeyError as exc:
        raise ValueError(
            f"SPARTAN.{key_label}={raw!r} contains unsupported placeholder "
            f"{{{exc.args[0]}}}. Only {{user}} is substituted; any other "
            f"placeholder is a config-author bug. Edit config/SPARTAN.yaml."
        ) from exc


def _check_not_scratch(name: str, value: str) -> None:
    """Refuse any resolved path on /data/scratch/.

    Spartan purges /data/scratch periodically without notice; cohort-A
    v2 results were lost to it (operator + lead 2026-06-09). Persistent
    runs MUST land on GPFS. Caller cannot opt out — this is by
    construction; the only way to make the loader emit a scratch path
    would be to put one in SPARTAN.yaml, which the test suite blocks too.
    """
    if value.startswith(SCRATCH_PREFIX):
        raise ValueError(
            f"{name} resolves to a scratch path ({value}); scratch is "
            "purged periodically and banned for persistent state. Point "
            "config/SPARTAN.yaml at /data/gpfs/projects/punim0264/..."
        )


def resolve_config(
    *, cohort: str, user: str, spartan: Any
) -> dict[str, str]:
    """Pick per-cohort fields off the loaded SPARTAN namespace,
    substitute {user}, scratch-validate. Returns a CLEW_* dict.

    `spartan` is the DotDict at CONFIG.SPARTAN.SPARTAN (use
    `_spartan_namespace_from_config` to fetch it). No override knobs
    (per operator 2026-06-09). If you want different values, edit
    config/SPARTAN.yaml.
    """
    cohort_up = cohort.upper()
    if cohort_up not in COHORTS:
        raise ValueError(
            f"cohort={cohort!r} unknown; expected one of {sorted(COHORTS)}"
        )

    def _get(key: str) -> str:
        try:
            raw = getattr(spartan, key)
        except AttributeError as exc:
            raise KeyError(
                f"SPARTAN.{key} missing from config; SPARTAN.yaml must "
                f"define it. (Loader does NOT default — see operator's "
                f"'fallback はダメ' directive 2026-06-09.)"
            ) from exc
        return _interpolate(raw, user=user, key_label=key)

    def _get_cohort(key: str) -> str:
        try:
            per_cohort = getattr(spartan, key)
        except AttributeError as exc:
            raise KeyError(
                f"SPARTAN.{key} missing from config."
            ) from exc
        # scitex_io load_configs preserves the nested mapping as a DotDict.
        try:
            raw = getattr(per_cohort, cohort_up)
        except AttributeError as exc:
            raise KeyError(
                f"SPARTAN.{key}.{cohort_up} missing — SPARTAN.yaml must "
                f"provide an entry for every cohort under {key}."
            ) from exc
        return _interpolate(raw, user=user, key_label=f"{key}.{cohort_up}")

    resolved: dict[str, str] = {
        "CLEW_PUNIM_ROOT": _get("PUNIM_ROOT"),
        "CLEW_RUNS_DIR": _get("RUNS_DIR"),
        "CLEW_SCITEX_HOME": _get("SCITEX_HOME"),
        "CLEW_SUPERVISOR_PATH": _get("SUPERVISOR_PATH"),
        "CLEW_WORKDIR_EXAMPLE": _get_cohort("WORKDIR_EXAMPLE"),
        "CLEW_SLURM_LOG_DIR": _get_cohort("SLURM_LOG_DIR"),
    }

    for name, value in resolved.items():
        _check_not_scratch(name, value)

    return resolved


# Module-level handle for the original fd-1 stream, set by __main__ before
# @stx.session takes over sys.stdout. emit_shell() writes the bash-eval
# export lines here so they reach the wrapper's `$(...)` unsullied by the
# session banner / "Congratulations!" / config dump that scitex_session
# prints unconditionally to whatever sys.stdout is at start/close time.
# None in test-mode (no __main__ swap done) → emit_shell falls back to
# sys.stdout so unit tests can still monkey-patch and capture.
_BASH_EVAL_STDOUT = None


def emit_shell(exports: dict[str, str], stream=None) -> None:
    """Print `export NAME='value'` lines safe to `eval` under bash set -u.

    Uses shlex.quote so embedded special chars don't corrupt the eval.
    `export` is intentional — the bash wrappers source the result and
    pass these vars through to child processes (sac, apptainer, python).

    Stream selection:
      - ``stream`` explicit → used as-is (tests).
      - else ``_BASH_EVAL_STDOUT`` (set by __main__ pre-session swap) →
        the saved original fd-1; bypasses @stx.session's Tee so the
        session banner / closing banner do NOT contaminate bash's
        ``$(...)`` capture.
      - else ``sys.stdout`` → fallback for in-process callers that
        skipped the __main__ swap (e.g. unit tests).
    """
    if stream is None:
        stream = _BASH_EVAL_STDOUT if _BASH_EVAL_STDOUT is not None else sys.stdout
    for name, value in exports.items():
        print(f"export {name}={shlex.quote(value)}", file=stream, flush=True)


def _resolve_config_dir(config_dir: str | None) -> Path:
    """Resolve the config directory, validating it contains SPARTAN.yaml."""
    cdir = Path(config_dir) if config_dir else (_repo_root() / "config")
    if not cdir.is_dir():
        raise FileNotFoundError(
            f"config dir not found: {cdir}. "
            f"$PAPER_SCITEX_CLEW_ROOT or _repo_root() pointed at a tree "
            f"that has no config/ subdir."
        )
    if not (cdir / "SPARTAN.yaml").is_file():
        raise FileNotFoundError(
            f"SPARTAN.yaml not found under {cdir}. "
            f"Expected {cdir / 'SPARTAN.yaml'}."
        )
    return cdir


@stx_session.session(
    archive_format="tar.gz", verbose=False, agg=False, notify=False
)
def main(
    cohort: str,
    user: str = None,
    config_dir: str = None,
    CONFIG=INJECTED,
) -> int:
    """Load SPARTAN.yaml via @stx.session, resolve cohort fields, emit shell exports.

    Parameters
    ----------
    cohort : str
        Cohort letter (A | B | C). Case-insensitive.
    user : str, optional
        Override $USER for {user} substitution. Defaults to $USER.
    config_dir : str, optional
        Override the config dir holding SPARTAN.yaml (defaults to
        ${PAPER_SCITEX_CLEW_ROOT}/config or the helper-relative repo
        root). When set, we re-load CONFIG explicitly from that dir
        (bypassing the decorator's CWD-relative ./config injection).
        Mostly used by tests.
    CONFIG : DotDict, injected
        Session config (filled by @stx.session). Holds the result of
        scitex_io.load_configs("./config") wrapped in a DotDict, so
        SPARTAN.yaml lands at CONFIG.SPARTAN.SPARTAN.<KEY>.

    Returns
    -------
    int
        Exit status (0 on success).
    """
    resolved_user = user or os.environ.get("USER")
    if not resolved_user:
        raise SystemExit(
            "FATAL: cannot resolve $USER for {user} substitution. "
            "Export USER or pass --user."
        )

    # Path-A: explicit config_dir override (tests + manual reruns from a
    # non-ROOT CWD). Re-load via scitex_io.load_configs from the
    # specified dir; the decorator's CWD-relative CONFIG injection is
    # ignored in this branch.
    if config_dir is not None:
        cdir = _resolve_config_dir(config_dir)
        from scitex_io import load_configs  # local import: only on override

        cfg = load_configs(config_dir=str(cdir))
        source = str(cdir)
        spartan = _spartan_namespace_from_config(cfg, source=source)
    else:
        # Path-B: trust the decorator's injected CONFIG. The __main__
        # block chdir'd to _repo_root() so load_configs("./config")
        # picked up ${ROOT}/config/SPARTAN.yaml. CONFIG is a DotDict.
        spartan = _spartan_namespace_from_config(
            CONFIG, source="@stx.session-injected CONFIG (./config)"
        )

    exports = resolve_config(cohort=cohort, user=resolved_user, spartan=spartan)
    emit_shell(exports)
    return 0


if __name__ == "__main__":
    # ----------------------------------------------------------------------
    # CWD pin: @stx.session calls load_configs(IS_DEBUG) with no
    # config_dir, which defaults to "./config" — CWD-relative. The bash
    # wrappers invoke us from arbitrary CWDs (interactive shell, sbatch
    # step dir, agent container, etc.), so we chdir to ${ROOT} here
    # BEFORE main() fires the decorator's session start. This guarantees
    # SPARTAN.yaml is discoverable regardless of who launched us.
    os.chdir(_repo_root())

    # ----------------------------------------------------------------------
    # stdout fence: scitex_session.start() prints a SciTeX banner +
    # arguments dump, and scitex_session.close() prints a
    # "Congratulations!" line — both unconditional (no `verbose` gate
    # on the banner path; the agg/notify knobs don't suppress them
    # either). For the bash-side `eval "$(python helper.py …)"`
    # pattern to work, fd 1 must contain ONLY the export lines.
    #
    # We dup fd 1 to a saved fd, redirect fd 1 → fd 2 so the session
    # noise lands on stderr (still visible interactively, ignored by
    # `$(...)`), and stash the saved fd via os.fdopen for emit_shell()
    # to write into. emit_shell falls back to sys.stdout when this
    # global is None (unit-test in-process callers don't do the swap).
    # ----------------------------------------------------------------------
    _saved_fd1 = os.dup(1)
    os.dup2(2, 1)
    _BASH_EVAL_STDOUT = os.fdopen(_saved_fd1, "w", buffering=1)
    try:
        main()
    finally:
        try:
            _BASH_EVAL_STDOUT.flush()
        except Exception:
            pass

# EOF
