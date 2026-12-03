# Enforcement map

What turns this repository's rules into checks a machine runs, for every
contributor (Claude, Codex, humans). Audited 2026-11-25 at develop `bbf5489`.

Levels: **error** = the check exits non-zero and fails its layer (CI job,
make target, hook block). **warning** = it reports and exits 0. **not run** =
the rule exists but nothing in this repo invokes it.

Deterministic = a script decides, no judgement. Judgement-only rules are
flagged as such, with the reason.

## 1. Audit: what already existed before this change

| Rule / check | Exists? | Configured here? | Runs where | Enforced | Incident it covers |
|---|---|---|---|---|---|
| `scitex-dev linter` STX rules (S001/S002/S008, S009/S010 verb-form, FM/P/IO, TQ/NM) | yes (scitex-dev 0.62.30, 100 rules incl. plugins) | `.scitex/dev/config.yaml` `project-type: research` is set | Claude PostToolUse `run_lint.sh` (global, Claude only, per edited `.py`); not in CI, no pre-commit, no make target | not run in CI. Today: `scripts/` 578 findings in 109 files (445 error-level, 123 warning, 10 info), `tests/` 1252 in 52 files (1166 error-level, 86 warning incl. NM001 x3 / NM002 x2 mocks) | none of today's (Python-only; no `.tex` rule) |
| STX "raster-composition" rule | not in `list-rules-all` | - | - | - | - |
| Number literal in manuscript prose | **no** rule in scitex-writer, scitex-dev or scitex-clew; no issue or card found | - | - | - | 1 (not covered) |
| `\vclaim` id must be a claims.json key | yes, repo test `tests/scripts/test_register_claims_specs.py::test_every_vclaim_cites_a_claims_json_id_verbatim` | - | CI `pr-tests` (passed, not skipped, run 45572468579) | error, but CI is skipped on docs-only PRs and no check is required (no branch protection) | 2 |
| Evidence producer declared for each spec | yes, same test file (`NO_PRODUCER = {"cohort_scope"}` allowlist, no reason field) | - | CI `pr-tests` | error for the spec table only; does not read `claims.json` | 4 (partial) |
| Store DSN guard `python -m scripts._store check` | yes (`scripts/_store`, `tests/scripts/test_store_guard.py`) | `make compile` only | make, CI test | error on `make compile`; **not** on `make register-claims` or the harnesses | 3 (partial) |
| Fleet-store prose rule (AGENTS.md "Use a private store") | prose | - | - | judgement-only | 3 |
| scitex-writer `ref_integrity` (refs/cites/xrefs) | yes (vendored 2.44.1) | no `paper/config.yaml`: default **error** | inside `make compile` | error | `??` refs |
| scitex-writer `media_provenance` | yes | not configured: default **off** | inside `make compile` | not run | 4 (figures only) |
| scitex-writer `table_decimals`, `caption_footnote`, `citation_trust` | yes | defaults | inside `make compile` | per-check defaults | - |
| scitex-clew `clew verify` / `gate-completeness` / claims without a locator | yes (clew CLI) | `.scitex/dev/config.yaml` `gate.enforce` (capsule gate only) | capsule submit gate only; host use resolves the fleet store when `SCITEX_STORE_DSN` is unset | not run on the paper | 4 |
| Held-out cohorts B/C | prose only (`_skills/paper-scitex-clew/SKILL.md`, `docs/README.md`) | - | - | judgement-only | 5 (not covered) |
| Mask/answer-key tests for B/C | yes (`COHORT_LAYOUT.md` lists them) | - | CI | error | answer leaks into solver data, not agent reads |
| Build leaves tracked files unchanged | no | - | - | - | 6 (not covered) |
| Vendored writer engine == pinned scitex-writer | no; scitex-writer is not pinned in any requirements file (vendored marker `00_shared/.scitex-writer-vendored-version` = 2.44.1; engine `pyproject.toml` says 2.24.0; host install is 2.24.1) | - | - | - | 7 (not covered) |
| Secret hygiene / subprocess env allowlist | yes (`tests/test_secret_hygiene.py`, `tests/test_subprocess_env_allowlist.py`) | - | CI `pr-tests` (passed, not skipped) | error, except on docs-only PRs | 8 |
| Quarantine markings | yes (`tests/test_quarantine_markings.py`) | - | CI `pr-tests` | error, except on docs-only PRs | docs |
| Docs link check | no | - | - | - | 9 |
| CI `pr-tests` | yes | `paths-ignore: docs/**, **.md` | GitHub Actions | not a required check (develop and main are unprotected) | 9: docs-only PRs get no check at all |
| `make check-leaks` (solver-facing names) | yes | yes | make (needs the runner image) | error | solver leak hygiene |
| pre-commit | no `.pre-commit-config.yaml` | - | - | - | - |
| ruff / other config | none in this repo | - | - | - | - |
| Copied dotfile Claude hooks | `.claude/` is gitignored; the copied dotfile hooks under `.claude/hooks/` (outside `paper/`) are untracked since 2026-12-03 and no `.claude/settings.json` registers them | not active | - | not run | none |
| Global Claude hooks (`~/.claude`, read-only here) | ~60 PreToolUse/PostToolUse/Stop hooks (git `-C`, worktree-only edits, background bash, rg/fd, mocks) | user-level | Claude only | error/warn | none of today's 1, 3, 4, 5, 6, 7 |
| AGENTS.md (Codex + humans) | prose: private store, leak hygiene, dataset-blind fixes | - | read at session start | judgement-only | 3, 5 (prose) |

## 2. Rule map (after this change)

Each check is one deterministic command. Run every report with `make check`
(CI runs the same commands). Levels live in `config/enforcement.yaml`.

**How to flip a rule.** Change its value in `config/enforcement.yaml` to
`error` in a reviewed PR. A one-off local run can override one rule with
`ENFORCE_<RULE>=error`. The "flip when" column names the condition.

The "today" column gives the violations at develop `bbf5489` plus this
change.

| # | Rule (`config/enforcement.yaml` key) | Command | Layer | Level | Today | Flip when | Deterministic |
|---|---|---|---|---|---|---|---|
| 1 | `numbers_in_prose`: numeric literal in the built `manuscript.tex` / `supplementary.tex` body outside `\vclaim` and allowed contexts | `make check-numbers` | repo check (CI `repo-checks`); upstream: scitex-writer issue [#517](https://github.com/scitex-ai/scitex-writer/issues/517) | **warning** | 443 (307 prose, 136 in compiled tables/figure captions) | the manuscript rewrite lands | yes |
| 2 | `\vclaim` id is a claims.json key | `pytest tests/scripts/test_register_claims_specs.py` | test (CI `pytest-on-ubuntu-py3-12`) | **error** | 0 | already error | yes |
| 3a | store-touching make target runs `$(STORE_GUARD)` first | `tests/scripts/test_enforcement.py` (every Makefile target must be classified) | test (CI) + make | **error** | 0 (8 guarded: register-claims, compile, e2-probes, e2-batch2, e3-faults, e4-materials, e4-dryrun, e5-cost) | already error | yes |
| 3e | the build resolves its root from the Makefile's own location (never the cwd), pins the writer engine's project root, and does not pass `BASH_ENV` to recipes; every store-touching target refuses to build one checkout from inside a different worktree of the same repository (`scripts/make/checkout-guard.sh`, part of `$(STORE_GUARD)`) | `tests/scripts/test_build_root.py` | test (CI) + make | **error** | 0 | already error | yes |
| 3f | `whole_paper_verify`: every registered claim of the paper is `OK` under `clew verify --strict` (private store) | `make verify-paper` (see "Whole-paper verify" below) | make | **error** | 0 | already error | yes |
| 3b | `scripts/register_claims.py` refuses a non-private DSN when run directly | guard in `__main__` | script | **error** | 0 | already error | yes |
| 3c | `store_entrypoints`: a Python entry point that imports clew/writer/`scitex_dev.store` without the guard | `make check-store-entrypoints` | repo check (CI) | **warning** | 6 (exp_02 templates, exp_07, exp_10 register/render, cohorts verify emit_grounding_ledger, render_dag) | each is guarded or exempted with a reason | yes |
| 3d | agent Bash that runs `clew` / `scitex-writer compile` / `register_claims.py` / `paper/compile.sh` on a non-private DSN | `.claude/hooks/paper/pretool_guard.sh store` | Claude PreToolUse hook | **block** | n/a | - | yes |
| 4 | `evidence_provenance`: claims.json `output_file` with no recorded session, no declared producer, and no reasoned entry in `config/evidence_allowlist.yaml`. **Held-out evidence is listed first and never opened** | `make check-evidence` | repo check (CI) | **warning** | 4: **HELD-OUT `data/cohort_b_bixbench/bix-06/summary.json` (claims `bix6_q1_answer`, `bix6_q5_answer`)**; `data/cohort_scope/summary.json`; `data/cohort_a_lint_full/summary.json`; `data/cohort_b_notebook_convert/summary.json` | each has a producer or session, or a reviewed allowlist reason | yes (the allowlist reason is a reviewed human decision) |
| 5a | agent access to held-out material (`config/heldout_paths.txt`) | `.claude/hooks/paper/pretool_guard.sh heldout` | Claude PreToolUse hook (Read, Grep, Glob, Bash, Edit, Write, MultiEdit, NotebookEdit) | **block** | n/a | operator unlock: start the session with `PAPER_HELDOUT_UNLOCK=<reason>` | yes |
| 5b | `heldout_references`: development file (Makefile, scripts/, tests/) names held-out material | `make check-heldout` | repo check (CI) | **warning** | 53 lines in 18 files | the held-out pipeline is separated, or each line is marked `heldout-ok: <reason>` | yes |
| 6a | `build_mutation`: the compile changed a tracked file outside the known generated list | `make compile` (snapshot before, compare after); `make check-build` | make | **warning** | not run here (no compile in this change); scitex-writer #516 rewrites claims.json | writer #516 is fixed | yes |
| 6b | `pdf_placeholders`: `[claim:...]`, `??` or `TODO` in the built PDFs (pdftotext) | `make check-pdf` | make, after a compile | **warning** | not run here; the claim-chain repair recorded 1 TODO | the rewrite leaves none | yes |
| 7 | `engine_drift`: vendored engine version == `scitex-writer` pin in requirements-dev.in == lock | `make check-engine-drift` | repo check (CI) + test | **error** | 0 (all 2.44.1; the pin was added by this change) | already error | yes |
| 8 | secret hygiene / subprocess env allowlist | `tests/test_secret_hygiene.py`, `tests/test_subprocess_env_allowlist.py` | test (CI) | **error** | 0 | already error; now also runs on docs-only PRs | yes |
| 9a | every PR gets checks: no path filters in workflows | `tests/scripts/test_enforcement.py` | test (CI) | **error** | 0 | already error | yes |
| 9b | `docs_links`: broken relative link in tracked Markdown (`GITIGNORED/` and held-out targets skipped) | `make check-docs` | repo check (CI, every PR) | **warning** | 1 (`docs/dev-runs/2026-11-25-claim-chain-repair.md` -> the S2 coverage report, not on develop) | that link resolves | yes |
| 10 | `evidence_bundle_fresh`: the committed `.scitex/clew/evidence-bundle.json` matches the checkout. (a) Every file it pins (each run's script, inputs and outputs, and every hashed node of a claim's graph) exists with the pinned sha256. (b) A directory a bundled run writes to holds no other tracked or untracked-not-ignored file. (c) `.scitex/writer/00_shared/claims.json` names the same claims, each with the bundle's source file, a bundled producing session, and the bundle's pin as its `output_hash`. Store-free, no clew CLI; files are hashed relative to this checkout's own root, so a linked worktree is checked against itself. Each finding names the file and the fix (`make paper-evidence`, then commit the bundle). Prevention: `make paper-evidence` re-exports the bundle as its last step (`EXPORT_EVIDENCE_BUNDLE`, also `make evidence-bundle`), passing `--project-root` explicitly | `make check-bundle` | repo check (CI `repo-checks`) + test (`tests/scripts/test_bundle_fresh.py`) | **error**, always (like `lint_ratchet`, not a `config/enforcement.yaml` key: the producers' sessions record every `config/*.yaml` as an input, so editing that file itself stales the bundle) | 0 at develop `3ad99f2`. Replayed on the two incidents: 119 findings at `a818b57~1` (2026-11-27: `config/DEV_RUNS.yaml`, `summarise_e5_cost.py`, the e5 summary, both Fig. 1 slice outputs, plus the claims they feed), 158 at `51714f3~1` (2026-11-28) | already error | yes |
| 11 | `local_paths`: a tracked file under the writer's document directories (`.scitex/writer/{00_shared,01_manuscript,02_supplementary,03_revision}/`: the flattened manuscript and supplementary, `clew_rendered.tex`, the latexdiff output, every template input the compile inlines) names a build-host path (`/home/<user>/`, `/Users/<user>/`, `/scratch/`, `/root/`, `/tmp/`, `/run/user/<uid>`, `.worktrees/`). Incident 2026-11-28: every `\clew@link` in the built `.tex` named `.worktrees/agent-<id>/...` of the agent whose clew (0.36.4, before project-relative exports) last rendered the claims, `\includegraphics` and the table `\input` named the compiling checkout, and latexdiff headers named a mktemp file. Fixed at the producers (scitex-writer 2.46.1 renders links, figure and table paths project-relative; 2.47.1 regenerates the diff in a nested project and labels its sides by commit). Scanned: `.tex` / `.bib` / `.json` / `.txt`; the vendored engine and its Markdown docs are not compile output. latexdiff comments quoting the previous version's removed text (`%DIF < `, `%DIFDELCMD < `) are not findings: this build did not write them | `make check-local-paths` | repo check (CI `repo-checks`) + test (`tests/scripts/test_local_paths.py`) | **error** | 0 | already error | yes |
| L | `lint_ratchet`: scitex-dev linter error count per `<file>::<rule>` does not rise above `config/lint-baseline.json` | `make lint-ratchet`; CI also runs `lint-compare origin/<base>` | CI `lint-ratchet` + make | **error** | baseline: 1942 error-level findings in 441 file/rule pairs (scitex-dev 0.63.0) | - | yes |

### Whole-paper verify (`make verify-paper`)

`make verify-paper` checks every registered claim of the paper with
`clew verify --strict --json`, against the private store only:

```bash
env -u BASH_ENV make -C <checkout> verify-paper
```

- `$(STORE_GUARD)` runs first: the checkout guard (rule 3e), then the
  private-store check (rule 3a).
- clew's JSON (one outcome per claim, with clew's details) is saved to
  `VERIFY_PAPER_JSON` (default `GITIGNORED/verify-paper.json`). This is the
  machine-readable output.
- `python -m scripts._enforce verify-paper FILE` prints the state table
  (outcome -> claims) and one line per claim that is not `OK`, with clew's
  reason. `--json` prints the same summary as JSON.
- The target exits with clew's own exit code. Nothing here re-classifies a
  claim, and output that is not clew's verify JSON is an error.
- `CLEW` is the clew CLI to run: by default the one beside `PAPER_PYTHON`
  (see "The paper interpreter" below).

**A fresh checkout starts with an empty record.** clew scopes the store by
`.scitex/clew/project-id`, which is not committed and is minted on first use.
It keys files by absolute path, so another checkout's runs are not this
checkout's lineage. In a new checkout, first re-run the producers and
register the claims, then verify:

```bash
env -u BASH_ENV make -C <checkout> paper-evidence verify-paper
```

`make paper-evidence` re-runs the `scripts/paper/` producers under
`@stx.session`. They read the archived development runs named in
`config/DEV_RUNS.yaml` and repeat no experiment. They run in `PAPER_PYTHON`
(default: the pinned test venv). The target registers the running-example
claim, slices it for Fig. 1, redraws Fig. 1, and then registers every claim
through `scripts/register_claims.py`, also in `PAPER_PYTHON`. Its last step re-exports `.scitex/clew/evidence-bundle.json`
(`clew bundle export` + `clew bundle verify`, both with `--project-root` set
to this checkout, then `make check-bundle`), so the regenerated evidence and
its bundle are always committed together (rule 10).

### The paper interpreter (incident 13)

Every Makefile recipe that runs this repository's Python runs `PAPER_PYTHON`,
never a bare `python3`. `PAPER_PYTHON` defaults to the pinned test venv
(`TEST_PY`, built from `requirements-dev.lock` on first use). Override it only
with an interpreter synced from the same lock (CI:
`PAPER_PYTHON=$PWD/.venv/bin/python`). The compile engine calls back into the
same interpreter (`SCITEX_WRITER_PYTHON`), and finds `clew` and `python3` on
its bin directory first.

Before any of that runs, `python -m scripts._enforce paper-python` checks the
interpreter. It fails unless the interpreter's scitex-writer is the release
pinned in `requirements-dev.in`: an older one is below the floor, and a
newer one disagrees with the vendored engine. Store targets run this check
inside `$(STORE_GUARD)`; the other targets run it as the `paper-python`
prerequisite. Incident 2026-11-29: `make compile` ran the diff and figure
steps on a host `python3` that carried scitex-writer 2.45.3. The output
named absolute figure paths, and `local_paths` caught it.

### Build deletions (incident 12)

A build may regenerate a tracked output; it may never delete one. Rule
`build_deletion` is always enforced:

- `build-compare` (run by `make compile` and `make check-pdf`) fails on any
  tracked file that is present in the snapshot and missing after the build.
  This includes files listed as generated.
- `make check-tracked-files` (part of `make check`, so CI `repo-checks`)
  fails on any tracked file missing from the working tree.
Incident 2026-11-29: on a host without `latexmk`, the diff compile failed,
and scitex-writer deleted the tracked `02_supplementary/supplementary_diff.pdf`
to avoid a stale PDF. The fix belongs in scitex-writer (scitex-writer#556):
check `latexmk` before writing anything, and keep a git-tracked diff PDF
after a failed compile. Until a writer release with that fix is pinned here,
`make compile` on a host without `latexmk` fails at `build-compare`. That
failure is intended: restore the file with `git checkout -- <path>`. Do not
commit the deletion.

### The lint ratchet and the 2026-08-18 ruling

`scitex-dev linter --new-only` is forbidden (operator ruling 2026-08-18): it
capped pre-existing findings to warning, so a package could stop honouring a
shared rule without anyone deciding to. The ratchet does not do that:

- Every finding is reported at its real severity.
- `config/lint-baseline.json` is a committed, visible ledger of error-level
  debt to burn down. It is not a permission.
- CI fails on any `<file>::<rule>` count above the ledger. A new file starts
  at zero.
- `make lint-baseline` refuses to raise any count.
- CI fails a PR whose ledger has any count above the base branch's ledger.

This design was approved by the researcher on 2026-11-25 under the 2026-08-18
ruling. After fixing findings, run `make lint-baseline` to lower the ledger.

### Judgement-only rules (no mechanical check)

| Rule | Why it cannot be mechanical |
|---|---|
| Fixes are general and dataset-blind (AGENTS.md) | Whether a change is "tuned to a task" is a semantic judgement about intent. Partly covered by `make check-leaks` (solver-facing names) and 5b. |
| An evidence allowlist entry's reason is acceptable | Accepting a number nothing can regenerate is a research decision. The check only enforces that the reason exists and is reviewed in a PR. |
| Post-freeze material is held out | The freeze date T is not set (`docs/hypotheses.md`). When it is, add its paths to `config/heldout_paths.txt` and 5a/5b apply mechanically. |

### Known limits

- The held-out hook sees tool arguments, not results. A broad `Grep` or `rg`
  over the repo root can still return lines from tracked held-out files,
  such as `scripts/cohorts/b_bixbench/capsules.txt`. 5b reports these files.
  Moving them out of the development tree is the structural fix.
- `.claude/` is gitignored for per-machine context. `.claude/settings.json`
  and `.claude/hooks/paper/` are force-added (`git add -f`); they are the only
  tracked files under `.claude/` besides the skill routing
  (`.claude/skills/SKILL.md` and the `paper-scitex-clew` symlink). A new file
  there needs `-f` too.
- The hooks are Claude Code only. Codex and humans get the same rules
  through CI (repo-checks, lint-ratchet, tests) and `make check`.

### Recommended branch protection (develop and main)

These are the settings recommended to the researcher. They are applied only
after the three jobs have reported green on develop at least once.

- Required status checks: `pytest-on-ubuntu-py3-12`, `repo-checks`,
  `lint-ratchet`.
- Require branches to be up to date: off.
- Required reviews: none.
- Enforce for admins: off.
- Allow force pushes: off.
- Allow deletions: off.
