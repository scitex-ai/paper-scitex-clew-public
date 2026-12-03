#!/usr/bin/env python3
"""Emit a SAC v3 ``spec.yaml`` for one (cohort, capsule).

CLI:
    python scripts/cohorts/_shared/spec/generate.py \\
        --cohort A --capsule capsule-7038571

Writes:
    <out-dir>/<agent-name>/spec.yaml

The fixed ``spec.yaml`` filename is required by SAC v0.21+ —
``config/_resolve.py::resolve_config`` searches
``<agents-dir>/<agent-name>/spec.yaml`` exclusively. The older
``<agent-name>.yaml`` convention used in v0.18-era specs returns
FileNotFoundError on ``sac agents start <agent-name>`` (verified live
against SAC v0.21.0 inside sac-base.sif on 2026-06-02).

Two roots, on purpose:

- ``--repo-root`` is the project root the GENERATOR itself reads
  from (prompt template, defaults). Inside a SAC SIF this is the
  SIF-visible bind mount (typically ``/work``).
- ``--host-repo-root`` is the project root the bare-host apptainer
  will resolve bind sources from. Default: ``$PAPER_SCITEX_CLEW_HOST_ROOT``
  env, falling back to ``--repo-root`` (bare-host invocation).
  Inside a SAC SIF for SAC-from-SAC spawn, this MUST be the
  bare-host project root (e.g. ``/home/<user>/proj/paper-scitex-clew``);
  passing the SIF-local ``/work`` instead made apptainer FATAL on
  ``bind source ... doesn't exist`` and silently hang the child
  capsule for 50 minutes (verified 2026-06-03 with capsule-0201225,
  diagnosed by proj-scitex-agent-container).

Default <out-dir> is ``<repo>/.scitex/agent-container/agents`` (the
project-local SAC search root), so ``sac agents start <agent-name>``
picks it up automatically when run from the repo root.

The emitted spec is v0.18.0-validator-clean: 4-bind mount discipline +
``relaxed: false`` (hardened apptainer defaults) + ``claude.model: haiku``
+ inlined stamped prompt. Phase-3 ACL fields are intentionally NOT
emitted because the v0.18.0 validator rejects unknown keys; once SAC
lands ``spec.comms.outbound/inbound`` (per
``GITIGNORED/SAC_EXPERIMENTAL_VALIDITY_GAPS.md``) we'll add them here.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Make the sibling _*.py modules importable when generate.py is invoked
# as a script (no package init needed).
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from _config import get_cohort  # noqa: E402
from _emit import build_spec, emit_yaml  # noqa: E402
from _args import build_argparser  # noqa: E402
from _spec_paths import repo_root as _repo_root  # noqa: E402


def _default_repo_root() -> Path:
    """Repo root.

    Priority:
      1. ``$PAPER_SCITEX_CLEW_ROOT`` env var
      2. ``/work`` if it exists — the canonical project mount inside the
         SAC SIF, and the GPFS path the bare host also sees, so emitted
         specs reference paths that resolve identically in and out of
         the container. This step is the load-bearing one: run from a
         worktree inside the SIF, step 3 finds the WORKTREE root, whose
         bind sources the bare host cannot see; /work fixes that.
      3. the marker-search SSoT (``scripts/_shared/_paths.py``), which
         walks UP for ``.git``. NEVER a parent count.
    """
    import os

    if env := os.environ.get("PAPER_SCITEX_CLEW_ROOT"):
        return Path(env)
    work = Path("/work")
    if work.is_dir():
        return work
    # Marker search, NEVER a parent count (was ``_HERE.parents[3]``).
    # Steps 1-2 above are untouched and are the ones that actually
    # resolve on Spartan. In a linked worktree ``.git`` is a FILE and
    # _paths.py matches it with .exists(), so this returns the worktree
    # root exactly as parents[3] did. DELIBERATE DIVERGENCE, the no-VCS
    # case: with no ``.git`` marker anywhere above, parents[3] returned
    # a path regardless (possibly the wrong one, silently) while this
    # RAISES ProjectRootNotFound. Failing loud is the point, not a bug.
    return _repo_root()


def _default_sif_path() -> Path:
    """Default SIF for the child capsule we're spawning.

    NOTE: this is the SIF the CHILD capsule will run on, not necessarily
    the SIF the generator itself is running on. Cohort-A/B/C agents need
    ``scitex`` available in /opt/venv-sac because the agent task path is
    decorated with ``@stx.session`` and uses ``stx.io.save`` / ``stx.plt``
    heavily (per ``scripts/cohorts/_shared/prompts/CLEW_EVAL_ADAPTER.md``).
    ``scitex`` is baked into ``sac-scitex.sif``, NOT into ``sac-base.sif``.

    When the generator runs inside ``sac-base.sif`` (the common case
    during dev iteration), inheriting ``$SINGULARITY_CONTAINER`` would
    give every child the wrong layer — they'd start and stamp the
    prompt, then die at ``import scitex`` on the translation playbook.
    So this helper derives the ``sac-scitex`` sibling instead, using
    the standard ``containers/<name>/<name>.sif`` layout:

        containers/sac-base/sac-base.sif   ->   containers/sac-scitex/sac-scitex.sif

    The substitution is a pure string transform on the path — we do
    NOT touch the filesystem here, because the host SIF directory
    typically isn't bound into the SAC SIF the generator runs on
    (main() emits a soft warning if the resolved path is invisible).
    Override with ``--sif`` for a different image (a pinned v0.20.0
    layer, a custom rebuild, or sac-base deliberately for a capsule
    that does NOT need scitex).

    Resolution order:
      1. ``$SINGULARITY_CONTAINER`` set + path contains a ``sac-base``
         segment + ends in ``sac-base.sif`` -> derive sac-scitex sibling.
      2. ``$SINGULARITY_CONTAINER`` set, any other value -> pass through
         (assume operator is already on the right layer).
      3. ``$SINGULARITY_CONTAINER`` unset -> walk the canonical
         search-path list (operator-overridable via
         ``CLEW_SIF_SEARCH_PATHS``, colon-separated), first existing
         file wins. Lets the launcher (and a fresh interactive
         operator) work without exporting ``SINGULARITY_CONTAINER`` —
         closes the 2026-06-06 wrapper retry #4 "RuntimeError: could
         not auto-detect SIF path" failure mode at its source.
      4. Env unset + nothing on disk -> raise, with the full candidate
         list inlined so the operator sees what was searched.
    """
    import os

    env = os.environ.get("SINGULARITY_CONTAINER")
    if env:
        if "/sac-base/" in env and env.endswith("/sac-base.sif"):
            sibling = env.replace("/sac-base/", "/sac-scitex/").replace(
                "/sac-base.sif", "/sac-scitex.sif"
            )
            return Path(sibling)
        return Path(env)

    # Env unset — walk the canonical Spartan-cohort search list.
    candidates = _default_sif_search_paths()
    for cand in candidates:
        if cand.is_file():
            return cand

    raise RuntimeError(
        "could not auto-detect SIF path; pass --sif explicitly "
        "(SINGULARITY_CONTAINER env var is not set AND no canonical "
        "candidate exists on disk). Candidates searched (in order):\n"
        + "\n".join(f"  - {c}" for c in candidates)
        + "\nOverride via CLEW_SIF_SEARCH_PATHS (colon-separated) or "
        "place sac-base.sif at one of the listed paths."
    )


def _default_sif_search_paths() -> list[Path]:
    """Canonical SIF search candidates for the SINGULARITY_CONTAINER-unset
    fallback path. First existing file wins.

    Order of priority: ``CLEW_SIF_SEARCH_PATHS`` env (colon-separated)
    is a full operator override bypassing every default; then the
    canonical Spartan cohort path on punim2354 (PR #97's recipe
    default), the same layout under punim0264 (the alt PUNIM used for
    runs scratch), then
    ``$HOME/scitex-containers/agent-container/sac-base.sif`` for
    interactive-test installs where the SIF lives in $HOME. Returned
    Paths need not exist.
    """
    import os

    raw = os.environ.get("CLEW_SIF_SEARCH_PATHS")
    if raw:
        return [Path(p) for p in raw.split(":") if p]
    user = os.environ.get("USER") or os.environ.get("LOGNAME") or "unknown"
    home = Path(os.environ.get("HOME", f"/home/{user}"))
    return [
        Path(
            f"/data/gpfs/projects/punim2354/{user}"
            "/scitex-containers/agent-container/sac-base.sif"
        ),
        Path(
            f"/data/gpfs/projects/punim0264/{user}"
            "/scitex-containers/agent-container/sac-base.sif"
        ),
        home / "scitex-containers/agent-container/sac-base.sif",
    ]


# ----------------------------------------------------------------------
# Fair-shared prompt composition (operator 2026-07-03).
#
# The scitex-arm and plain-arm prompts MUST be byte-identical within a
# cohort EXCEPT for one block — the method injection (the treatment).
# Any other wording/framing/answer-spec/keying difference is a CONFOUND
# (a prior per-arm submission-contract divergence scored scitex 0/12 vs
# plain 12/12). To guarantee fairness structurally we compose the prompt
# from a shared base + a per-arm method partial at a single slot:
#
#   prompt_base.tmpl   — EVERYTHING both arms share: task framing, mount
#                        description, the canonical BARE-ARRAY submission
#                        contract + keying, honest-abstention, the
#                        reproduce-not-copy source rules, and a single
#                        ``{{METHOD_BLOCK}}`` placeholder.
#   method_scitex.tmpl — the SciTeX/Clew treatment (the scitexification
#                        skill, @stx.session/clew lineage, /prompts +
#                        /workdir-example).
#   method_plain.tmpl  — the neutral equivalent at the SAME slot ("solve
#                        it however you like; no required method").
#
# generate.py inlines ``method_<arm>.tmpl`` into the base's
# ``{{METHOD_BLOCK}}`` slot, selected by --arm. An explicit --prompt-tmpl
# still wins (back-compat); a template carrying no {{METHOD_BLOCK}} is
# used verbatim (a fully-standalone legacy template).
# ----------------------------------------------------------------------

_SHARED_REL = ("scripts", "cohorts", "_shared")
_METHOD_BLOCK_TOKEN = "{{METHOD_BLOCK}}"


def _shared_dir(repo_root: Path) -> Path:
    """The ``scripts/cohorts/_shared`` dir under ``repo_root``."""
    return repo_root.joinpath(*_SHARED_REL)


def _resolve_base_tmpl_path(repo_root: Path, prompt_tmpl_arg: Path | None) -> Path:
    """Resolve the base prompt-template FILE to read.

    Priority:
      1. explicit ``--prompt-tmpl`` — honored verbatim (back-compat).
      2. the fair composed base ``prompt_base.tmpl`` (the source of truth).
      3. legacy standalone ``prompt.tmpl`` — ONLY when ``prompt_base.tmpl``
         is absent, so old callers / test fixtures that ship only the
         standalone ``prompt.tmpl`` keep resolving a template.
    """
    if prompt_tmpl_arg is not None:
        return prompt_tmpl_arg
    shared = _shared_dir(repo_root)
    base = shared / "prompt_base.tmpl"
    if base.exists():
        return base
    return shared / "prompt.tmpl"


def _compose_prompt(repo_root: Path, arm: str, base_text: str) -> str:
    """Inline the per-arm method partial into the base ``{{METHOD_BLOCK}}`` slot.

    When ``base_text`` carries no ``{{METHOD_BLOCK}}`` token — a
    fully-standalone legacy template (the old ``prompt.tmpl`` /
    ``prompt_plain.tmpl``, or the regenerated composed copies) passed via
    ``--prompt-tmpl`` — it is returned unchanged (nothing to compose).
    Otherwise the arm's ``method_<arm>.tmpl`` partial is substituted at that
    single structural slot, so the two arms' rendered prompts differ ONLY in
    this block. Fails loud if the method partial is missing.
    """
    if _METHOD_BLOCK_TOKEN not in base_text:
        return base_text
    method_path = _shared_dir(repo_root) / f"method_{arm}.tmpl"
    if not method_path.exists():
        raise FileNotFoundError(
            f"base prompt template declares {_METHOD_BLOCK_TOKEN} but the "
            f"method partial for arm={arm!r} is missing: {method_path}. "
            "Expected scripts/cohorts/_shared/method_{scitex,plain}.tmpl."
        )
    # Strip the partial's trailing newlines so the base's own blank-line +
    # ``---`` separator around the slot is preserved exactly (a clean,
    # single-region diff between arms).
    method_text = method_path.read_text().rstrip("\n")
    return base_text.replace(_METHOD_BLOCK_TOKEN, method_text)


def main(argv: list[str] | None = None) -> int:
    args = build_argparser().parse_args(argv)
    cohort = get_cohort(args.cohort)
    import os

    repo_root = args.repo_root or _default_repo_root()
    # host_repo_root: where the bare-host apptainer will resolve bind
    # sources. Priority: CLI flag > env var > fall back to repo_root
    # (back-compat for bare-host invocations).
    host_repo_root = (
        args.host_repo_root
        or (
            Path(env)
            if (env := os.environ.get("PAPER_SCITEX_CLEW_HOST_ROOT"))
            else None
        )
        or repo_root
    )
    sif_path = args.sif or _default_sif_path()
    # runs_root + prompts_dir: bind sources → derived from host_repo_root
    runs_root = (
        args.runs_root or host_repo_root / "runs" / f"cohort_{cohort.letter.lower()}"
    )
    # Plain (no-skill) arm uses --no-prompts-bind so the /prompts:ro
    # bind is omitted entirely. The /prompts dir on the scitex side
    # holds the SciTeX/Clew playbook, which would skill-hint the plain
    # baseline even by directory listing. None here -> build_spec
    # skips the bind + the {{TREE_PROMPTS}} substitution falls through
    # to the host-path-not-supplied marker (which the plain template
    # doesn't render anyway).
    prompts_dir = (
        None
        if args.no_prompts_bind
        else (
            args.prompts_dir
            or host_repo_root / "scripts" / "cohorts" / "_shared" / "prompts"
        )
    )
    # prompt: READ locally → derived from repo_root (SIF-visible). Composed
    # from prompt_base.tmpl + method_<arm>.tmpl (fair-shared-prompt); see
    # _compose_prompt / _resolve_base_tmpl_path above. An explicit
    # --prompt-tmpl still wins (back-compat).
    # out_dir: WRITTEN locally → derived from repo_root.
    base_tmpl_path = _resolve_base_tmpl_path(repo_root, args.prompt_tmpl)
    out_dir = args.out_dir or repo_root / ".scitex" / "agent-container" / "agents"

    # repo_root + prompt_tmpl are LOCAL paths — must exist for the
    # generator to read them. prompts_dir + runs_root are HOST-side
    # bind sources; they may not be visible from inside the SIF, so
    # we deliberately don't `.exists()` them (the host apptainer is
    # the authority on their existence at spawn time; SAC's upstream
    # fail-loud guard from the planned (a) PR will catch typos there).
    for label, p in [
        ("repo_root", repo_root),
        ("prompt_tmpl", base_tmpl_path),
    ]:
        if not p.exists():
            raise FileNotFoundError(f"{label} does not exist: {p}")
    # SIF: we deliberately do NOT require the SIF path to exist from
    # the generator's vantage point. The generator typically runs
    # INSIDE a SAC SIF (where the bare-host SIF directory isn't bound
    # in), while `sac agents start` runs on the bare host (where it
    # does resolve). The default for cohort capsules is the sac-scitex
    # sibling of $SINGULARITY_CONTAINER — see `_default_sif_path()` for
    # why. A soft warning keeps obvious typos visible without blocking
    # the canonical flow.
    if not sif_path.exists():
        sys.stderr.write(
            f"[spec/generate] WARN: sif path not visible from here: "
            f"{sif_path} (expected when generating from inside a SAC "
            "SIF — the bare-host containers/ dir typically isn't bound "
            "in; verify the path resolves on the bare host before "
            "`sac agents start`).\n"
        )

    prompt_tmpl = _compose_prompt(repo_root, args.arm, base_tmpl_path.read_text())

    # build_spec uses host_repo_root as the bind-source prefix; runs_root
    # and prompts_dir are already host-rooted above.
    # M2a/M2b: a non-positive int from the CLI means "omit the cap" —
    # build_spec interprets None as omit. Keep the CLI parser type=int
    # so operators get a clean ValueError on garbage instead of a
    # silent skip.
    max_output_tokens = (
        args.max_output_tokens
        if args.max_output_tokens and args.max_output_tokens > 0
        else None
    )
    max_turns = args.max_turns if args.max_turns and args.max_turns > 0 else None

    # host_sac_src: CLI > env > None=omit. Lets the cohort launcher
    # bake the bind once via env without every per-capsule call
    # repeating the long /data/gpfs/... path on the command line.
    host_sac_src = args.host_sac_src or (
        Path(env) if (env := os.environ.get("PAPER_SCITEX_CLEW_HOST_SAC_SRC")) else None
    )
    # host_sac_target stays None unless the operator overrode it
    # (build_spec applies its own canonical default for the standard
    # sac-base / sac-scitex Python-3.12 venv layout).
    host_sac_target_kw = (
        {"host_sac_target": args.host_sac_target} if args.host_sac_target else {}
    )
    # host_scitex_src + host_scitex_clew_src: mirror host_sac_src pattern.
    # CLI > env > None=omit. Lets the cohort launcher set them once via
    # env so per-capsule generate.py calls stay short. Empty/unset on
    # the plain (no-skill) arm — that arm intentionally does NOT inject
    # scitex packages, the baseline must work without them.
    host_scitex_src = args.host_scitex_src or (
        Path(env)
        if (env := os.environ.get("PAPER_SCITEX_CLEW_HOST_SCITEX_SRC"))
        else None
    )
    host_scitex_target_kw = (
        {"host_scitex_target": args.host_scitex_target}
        if args.host_scitex_target
        else {}
    )
    host_scitex_clew_src = args.host_scitex_clew_src or (
        Path(env)
        if (env := os.environ.get("PAPER_SCITEX_CLEW_HOST_SCITEX_CLEW_SRC"))
        else None
    )
    host_scitex_clew_target_kw = (
        {"host_scitex_clew_target": args.host_scitex_clew_target}
        if args.host_scitex_clew_target
        else {}
    )
    # gate_venv: CLI > env > None=omit — mirrors the host_* overlay
    # pattern. When set, build_spec bind-mounts the venv ro at its own
    # host path AND injects CLEW_GATE_CLI=<venv>/bin/scitex-dev into the
    # apptainer env so the in-capsule clew_submit.py resolves the
    # submission gate to this container-python venv (the baked SIF
    # scitex-dev predates the `gate` subcommand). Unset -> unchanged.
    gate_venv = args.gate_venv or (
        Path(env) if (env := os.environ.get("CLEW_GATE_VENV")) else None
    )
    # solver_venv: CLI > env > None=omit — mirrors the gate_venv / host_*
    # pattern. When set, build_spec bind-mounts the full-scitex-stack
    # ANALYSIS venv ro at its own host path AND injects SOLVER_PYTHON=<venv>/
    # bin/python (+ PYTHONNOUSERSITE=1 / PYTHONPATH= / MPLCONFIGDIR) into the
    # apptainer env so the solver runs its analysis with a python that can
    # `import scitex` (the baked SIF /opt/venv-sac python is stripped).
    # Bare `python` is left untouched — SAC's own boot python is unaffected.
    # Unset -> unchanged (no bind, no env).
    solver_venv = args.solver_venv or (
        Path(env) if (env := os.environ.get("CLEW_SOLVER_VENV")) else None
    )

    # opt_tmp_dir: node-local /opt/tmp bind source (2026-07-04 inode fix).
    # The launcher's _node_local_env.sh pins CLEW_OPT_TMP_BASE under the
    # node-local $TMPDIR (per array-task) so the container's /opt/tmp (heavy
    # tmp + the apptainer-env cache redirects) never writes to the GPFS
    # RUNS_DIR that hit its inode quota. The bind source is
    # ``<base>/.opt-tmp``; the launcher mkdirs the SAME path before start.
    # Unset -> build_binds keeps the GPFS <workdir>/.opt-tmp default
    # (back-compat for CI / bare-host smokes).
    opt_tmp_dir = (
        Path(env) / ".opt-tmp" if (env := os.environ.get("CLEW_OPT_TMP_BASE")) else None
    )

    # credentials_file: Anthropic-direct auth (no --engine). Emit an
    # EXPLICIT spec.claude.credentials_file — SAC's implicit live-creds
    # staging dropped the Spartan capsule to the interactive OAuth screen
    # (remote-launch test 2026-07-05). Default: the invoking user's live
    # OAuth snapshot; override via CLEW_CREDENTIALS_FILE. Provider mode
    # (engine set) authenticates via the token env instead — no creds.
    credentials_file = (
        None
        if args.engine_url
        else Path(
            os.environ.get("CLEW_CREDENTIALS_FILE")
            or Path.home() / ".claude" / ".credentials.json"
        )
    )

    spec, agent_name = build_spec(
        cohort=cohort,
        capsule_id=args.capsule,
        repo_root=host_repo_root,
        sif_path=sif_path,
        runs_root=runs_root,
        prompts_dir=prompts_dir,
        prompt_tmpl=prompt_tmpl,
        arm=args.arm,
        claude_model=args.claude_model,
        runtime=args.runtime,
        a2a_port=args.a2a_port,
        no_channels=args.no_channels,
        engine_url=args.engine_url,
        auth_token_env=args.auth_token_env,
        credentials_file=credentials_file,
        workdir_example_dir=args.workdir_example,
        max_output_tokens=max_output_tokens,
        max_turns=max_turns,
        submit_gate=args.submit_gate,
        host_sac_src=host_sac_src,
        host_scitex_src=host_scitex_src,
        host_scitex_clew_src=host_scitex_clew_src,
        gate_venv=gate_venv,
        solver_venv=solver_venv,
        opt_tmp_dir=opt_tmp_dir,
        **host_sac_target_kw,
        **host_scitex_target_kw,
        **host_scitex_clew_target_kw,
    )
    rendered = emit_yaml(spec)

    if args.print or args.dry_run:
        sys.stdout.write(rendered)
        if args.dry_run:
            return 0

    agent_dir = out_dir / agent_name
    agent_dir.mkdir(parents=True, exist_ok=True)
    # SAC v0.21+ resolve_config requires the fixed filename `spec.yaml`
    # under the per-agent directory; the agent_name lives in the dir
    # name (dir-as-SSoT), not the file name.
    spec_path = agent_dir / "spec.yaml"
    spec_path.write_text(rendered)
    sys.stderr.write(f"[spec/generate] wrote {spec_path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# EOF
