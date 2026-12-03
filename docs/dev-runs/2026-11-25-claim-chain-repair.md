# Claim-chain repair, store-free part — dev run 2026-11-25

Follow-up to the S2 measurement
([`2026-11-25-s2-claim-coverage.md`](2026-11-25-s2-claim-coverage.md),
branch `docs/s2-claim-coverage-20261125`, PR #277). S2 found 0/68 manuscript
claim occurrences (31 unique ids) resolving through clew, and listed five
blockers, (a) to (e). This run fixes what can be fixed without a store and
without re-running analyses. For (d) and (e) it writes the ordered plan, which
needs a store and analysis re-runs, so nothing in that plan was run here.

Constraints kept:

- No clew store was written. The one command that went through clew's API
  (minting the six new writer claims, below) ran against a scratch copy of
  the clew database, pointed to by `SCITEX_CLEW_DB_PATH`.
  `SCITEX_STORE_DSN` was unset. The live `CLEW_DB` sha256 was
  `ddf846b7…5246d37` before and after every step.
- `register_claims.py` was not run.
- Held-out cohorts B and C were not touched.

## (a) Producers that moved — 25 occurrences, 11 claim ids

**Finding.** No writer file points at a script. Every writer claim in
`00_shared/claims.json` names only its evidence file (`output_file`), and all
four of those files are still at the paths the moved producers write to:

| claim group | evidence file | producer now |
|---|---|---|
| `n_format_exts`, `n_both_formats`, `n_save_formats`, `n_load_formats`, `n_linter_rules`, `n_linter_categories` | `data/exp_package_stats/summary.json` | `scripts/scitex_packages/exp_package_stats.py` |
| `n_roundtrip_pass`, `n_roundtrip_total` | `data/exp_round_trip_io/summary.json` | `scripts/scitex_packages/exp_round_trip_io.py` |
| `n_session_patterns`, `n_session_runs`, `n_session_structure_ok` | `data/exp_session_patterns/summary.json` | `scripts/scitex_packages/exp_session_patterns.py` |
| `grouper_n_files`, `grouper_n_nodes`, `grouper_compression` | `data/exp_07_grouper_dedup/summary.json` | `scripts/clew_demos/exp_07_grouper_dedup.py` |

The old `scripts/exp_*.py` paths exist only in the legacy clew SQLite store,
in the `runs` rows of the 2026-04-18 sessions that produced these files. That
store was read on a copy, with SQLite `mode=ro`:

| session | recorded script | recorded output hash = writer `output_hash` | run status |
|---|---|---|---|
| `2026Y-04M-18D-02h57m11s_6qto` | `scripts/exp_package_stats.py` | yes | success, exit 0 |
| `2026Y-04M-18D-03h03m44s_GMMT` | `scripts/exp_round_trip_io.py` | yes | **failed, exit 1** |
| `2026Y-04M-18D-03h14m25s_cet2` | `scripts/exp_session_patterns.py` | yes | success, exit 0 |
| `2026Y-04M-18D-03h08m33s_G2zC` | `scripts/exp_07_grouper_dedup.py` | yes | success, exit 0 |

Each recorded `script_hash` equals the sha256 prefix of the script as it was
committed in `2eea420` (2026-04-18). The move in `4182118` (2026-05-04) was a
pure rename. The bytes changed later, in the path-anchor fixes of
2026-07-29 (`20162ff`, `e4df3be`). So the old sessions are true records of
those exact evidence bytes, but they were made by an older version of each
script. Re-keying the recorded path would therefore not give a valid chain to
today's scripts. Only a re-run gives one (plan step 3).

The `exp_round_trip_io` evidence came from a run that clew recorded as
**failed (exit 1)**. Its `summary.json` was still written. The re-run must
decide whether `n_roundtrip_pass` and `n_roundtrip_total` are reported from a
successful run.

**Fix in this PR.** The claim declaration now records each producer's
current location:

- `ExperimentSpec.producer` in `scripts/_register_claims/_specs.py` is set
  for every experiment.
- The registrar's provenance report prints the declared producer next to each
  unlinked evidence file, so the re-run instructions name the right script.
- `tests/scripts/test_register_claims_specs.py` checks two things. Each
  declared producer must exist, and each must name its evidence directory.
  The next move then fails a test instead of breaking the chain silently.

**Count: 11 claim ids / 25 occurrences now carry a correct producer
declaration. 0 of them resolve through clew yet**, because that needs the
re-run and the registration in the plan below.

## (b) `data/cohort_scope/summary.json` — 10 occurrences, 4 claim ids

**Finding: never generated, so the pointer is not stale.**

- `git log --all -- data/cohort_scope` shows exactly one commit, `75f0d6a`
  ("backup: local correct manuscript WIP before Spartan sync 20260530"). It is
  only on `origin/backup/local-manuscript-20260530` and was never on
  `develop`.
- The file describes itself as a *"Static cohort-scope inventory … Updated
  when a new cohort is admitted"*. It was hand-written.
- Its sha256 is `f514f997…e351c`, exactly the `output_hash` that
  `claims.json` records for `cohort_a_n_size`, `cohort_b_n_size`,
  `cohort_c_n_size` and `cohort_c_dataset_gb`.
- No script anywhere in history writes it.

**Not restored, on purpose.** Restoring it from the backup branch would make
the evidence gate pass with a hand-typed number. That is the
`cohort_a_v0_pilot` anti-pattern, which `_specs.py` already retired. The spec
now says `producer=None` and gives the reason. The test pins `cohort_scope` as
the only experiment with no producer.

**Open item (b1).** Write a producer under `@stx.session` that derives each
count from its source of truth and saves it with `stx.io`. One discrepancy
must be resolved first. `cohort_a_n_size` renders **49**, but
`scripts/cohorts/a_corebench/capsules.txt` has **90** non-comment lines. The
paper's "Python-easy subset" definition has to be written down as code or
config before 49 can be produced. Cohort B and C sizes are held out, so this
run did not touch them. Their producer belongs to whoever owns the held-out
material.

**Count: 0 fixed, 4 claim ids / 10 occurrences open.**

## (c) Abstract placeholders `cohorta_inter_*` — 4 occurrences in the build (+6 outside it)

**Finding.**

- Commit `2d3e86b` added the macros with the note *"to be filled from
  `data/exp_cohort_a_v1/figures/fig_cohort_a_apples_to_apples.csv` at build
  time"*.
- That CSV is tracked. It is written by
  `scripts/paper/make_apples_to_apples_figure.py` and holds the per-arm,
  per-stratum `n_pass` and `n_total`.
- Two independent defects:
  1. No `ExperimentSpec` read the CSV, so no writer claim existed.
  2. Even with a claim, the tex cited the **underscored** id. scitex-writer
     defines `\vclaim` macros under the id with every non-alphanumeric
     character removed (`cohorta_inter_allq_rate` → `cohortainterallqrate`).
     An underscored citation can never match.

**Fix in this PR.**

- New spec `exp_cohort_a_v1`. It uses a plain `csv` loader, for the same
  reason the registrar reads JSON without `stx.io`. It declares the producer
  above. It mints six claims through the registrar's own path,
  `Registrar.run_spec` → `sw.claim.add`, run against a scratch clew copy:
  - `cohorta_inter_allq_rate`, `cohorta_inter_textq_rate`,
    `cohorta_inter_figq_rate`: the scitex arm's rate, computed from
    `n_pass/n_total`.
  - `cohorta_inter_allq`, `cohorta_inter_textq`, `cohorta_inter_figq`:
    `n_pass/n_total`.
  - Each claim's context shows both arms, so the tie that the abstract asserts
    can be read from the claim itself.
- `abstract.tex` and `section_6_discussion.tex` now cite the normalised ids.
  **Superseded:** writer 2.44.1 (#279) resolves the real id, so every cite
  now uses the real id. See "Update after the writer 2.44.1 re-vendor" below.
- The three abstract rates were added to `HOVER_WHITELIST`. They take effect
  at the next full registration.
- **`cohorta_inter_ncaps` has no producing output.** The intersection size is
  printed to stdout by the producer and written to no file. The abstract now
  shows `[TODO: capsule count, no producing output]`, and the build emits
  `Package paper Warning: TODO claim cohorta_inter_ncaps has no producing
  output …` in the LaTeX log.
- New test: every `\vclaim` id in the manuscript and supplementary sources
  must have a writer claim. A future placeholder then fails the test before
  it can reach the PDF.

**Count: 3 of the 4 in-build placeholder occurrences fixed with
script-derived values, and 1 replaced by an explicit, build-reported TODO. All
6 occurrences outside the build (`section_6_discussion.tex`) also resolve
now.** Values are rendered from the CSV: all-Q 98.5%, text-Q 100.0%,
figure-Q 90.0%.

## Other hand-typed values found while tracing (not fixed here)

These are in the abstract. They look script-derived but are not:

- `n_verification_levels` is `lambda s: "3"`. It is a literal in
  `_specs.py`, not read from `data/exp_09_clew_levels/summary.json`, whose
  keys are `level1`, `level2` and `level3`.
- `crossref_n_records` renders `167M` from a hard-coded fallback in
  `crossref_records()`. The summary records `snapshot.n_records = -1`, so the
  fallback is what reaches the PDF.
- `section_6_discussion.tex` (not in the build) types "26-capsule" by hand.
  It is the same quantity as `cohorta_inter_ncaps`.

## Compile check

The check was `make compile`, made store-free:

- The clew CLI was hidden with `SCITEX_WRITER_CLEW_BIN=/nonexistent`, so
  neither `clew export-claims` nor `clew verify` could open a store.
- `SCITEX_STORE_DSN` was unset.
- `BASH_ENV` was unset. The agent shell's `BASH_ENV` changes directory on
  start-up, which broke the writer's relative `./config` sourcing. This is
  not a project bug.
- The writer engine was a scratch venv with scitex-writer 2.32.1, matching the
  vendored tree. The interpreter's 2.24.1 has no `figures render`.
- The live clew store hash was unchanged.

**The PDF builds.** It is 42 pages; the exit code is non-zero only because of
the diff stage and the bibtex warnings.

- The abstract shows `[TODO: capsule count, no producing output]`.
- `manuscript.log` carries `Package paper Warning: TODO claim
  cohorta_inter_ncaps has no producing output …`.
- `claims_rendered.tex` defines all six new macros:

  | claim | value |
  |---|---|
  | `cohortainterallqrate` | `98.5\%` |
  | `cohortaintertextqrate` | `100.0\%` |
  | `cohortainterfigqrate` | `90.0\%` |
  | `cohortainterallq` | `66/67` |
  | `cohortaintertextq` | `57/57` |
  | `cohortainterfigq` | `9/10` |

**Found while checking the PDF, and not fixed here: no `\vclaim` value
renders in this build.** The PDF text has 63 `[claim:…]` placeholder strings.
They cover the long-registered claims, not only the new ones. This happens
before and after this PR, so the S2 inventory, which read values from
`claims_rendered.tex`, overstated what the PDF shows.

- **Cause.** The vendored writer 2.32.1 wraps the claims block in
  `\IfFileExists{../../00_shared/claims_rendered.tex}{…}{}`. That path is
  resolved against the TeX working directory, so the false branch is taken
  and no claim macro is ever defined.
- **Upstream status.** scitex-writer fixed this on develop on 2026-08-18
  (`14bd1f8b`, plain `\input`, together with single-`#` rendering). The
  current release is v2.43.22.
- **Partial fix does not work.** Swapping in only the new `packages.tex` is
  not enough. The 2.32.1 renderer's `##` tokens then print `[claim:#2]`,
  which was tried and reverted.
- **Fix: re-vendor the writer tree.** Run `scitex-writer update-project`
  from scitex-writer ≥ 2.43. It touches only `engine-vendored` files, so it
  belongs in its own PR. After it, the placeholder count should fall to 0
  plus the one TODO.

## Plan for (d) and (e) — ordered, NOT executed

### Step 1. Reconcile the environment (one interpreter, one store)

- **Version.** Use **scitex-clew 0.36.4**, the latest on PyPI and equal to
  `origin/develop`. With it, use scitex-dev ≥ 0.66 (0.66.1 on PyPI), which
  provides the store, and scitex-session 0.7.0.
- **Lockfile.** Bump `requirements-dev.in`. Then run `make test-lock` and
  `make test-env`, and use that pinned venv's interpreter for every step
  below.
- **Retire the old interpreter.** Stop using `~/.venv` (scitex-clew 0.17.0)
  for this paper.
- **Record the versions.** Write `which python` and `pip freeze | rg scitex`
  into the run record.

### Step 2. Choose the store and provision the role (operator, privileged)

- **Store.** Use the **private** PostgreSQL store: socket
  `/run/user/1000/stxpg`, port 55999. Never `fleet-store-host`.
  - Set `SCITEX_STORE_DSN` to that socket and port in the project's run
    environment only, for example in a sourced `env/private-store.env`.
    Never set it globally.
  - Replace the `CLEW_DB` SQLite line in `config/PATH.yaml` with a note that
    the paper's clew store is that DSN. Clew ≥ 0.34 is PostgreSQL-only and
    cannot read the SQLite file.
- **Legacy SQLite file.** Keep the 49-run `.scitex/clew/runtime/clew.db` as a
  read-only legacy archive. Do not migrate it: its runs record pre-move
  script bytes (see (a)), and its round-trip run failed.
- **Role setup.** Fixes `role "ywatanabe__cli" does not exist`. Run these as
  the cluster superuser of the private instance:
  1. Create the managed roles if they are absent. `scitex_store_owner` is
     `NOLOGIN`. `scitex_rw` is `NOLOGIN` and gets DML through grants.
  2. `CREATE ROLE ywatanabe__cli LOGIN IN ROLE scitex_rw;`
  3. As the migration identity, run `scitex_dev.store.provision_store_acl(target,
     schema)` for each clew store plugin. It creates the schema under
     `scitex_store_owner` and grants DML to `scitex_rw`.
  4. Confirm with `inspect_store_acl`.

  **Superseded (see the update at the end):** do NOT create the default
  names on the shared private cluster. scitex_dev detects
  `scitex_store_owner` + `scitex_rw` cluster-wide, which turns every
  database there into a managed store and breaks the harnesses' fresh
  per-run databases. Use the paper-scoped `paper_scitex_clew_owner` /
  `paper_scitex_clew_rw` instead.
  
  Application logins never create DDL. The S2 report's read-only probe failed
  for this reason, so this step must come first.

### Step 3. Re-run the producers under `@stx.session`

Each group writes into the private store, from the pinned interpreter, at the
producer's current path.

1. **Recorded before, moved and edited since (a):**
   - `scripts/scitex_packages/exp_package_stats.py`
   - `scripts/scitex_packages/exp_round_trip_io.py`. Require exit 0 (the
     recorded run failed).
   - `scripts/scitex_packages/exp_session_patterns.py`
   - `scripts/clew_demos/exp_07_grouper_dedup.py`
2. **Never recorded (d):**
   - `scripts/clew_demos/exp_02_tamper_detection.py`, which produces
     `tamper_*` and `n_tamper_types`.
   - `scripts/clew_demos/exp_09_clew_levels.py`. First change the spec so
     that `n_verification_levels` is derived from the summary, not `"3"`.
   - `scripts/scitex_packages/exp_scholar_citations.py`. First make the
     producer record `snapshot.n_records`, then drop the `167M` fallback.
3. **Producer exists but is not session-based (c):**
   - Port `scripts/paper/make_apples_to_apples_figure.py` to `@stx.session`,
     `stx.io` and figrecipe. It currently reads `/tmp` verifier summaries and
     writes with raw `open()` and matplotlib.
   - Commit its two verifier inputs as tracked cohort-A run outputs, and
     load them with `stx.io`.
   - Have it also save a `summary.json` with `n_intersection_caps`.
   - Then add `cohorta_inter_ncaps` to the `exp_cohort_a_v1` spec, and
     restore `\vclaim{cohorta_inter_ncaps}` in the abstract in place of the
     TODO.
4. **No producer (b):** write the cohort-scope producer from step (b1) for
   cohort A. Leave B and C to the owner of the held-out material.

Every re-run changes evidence bytes. A changed number is a finding, so review
the `git diff data/` before step 4.

### Step 4. Register the claims in clew

From the pinned interpreter, with the private-store environment:

1. Run `python scripts/register_claims.py` with `CLEW_REGISTER_MODE` unset
   (dry run). Read the printed plan.
   - It rewrites `claims.json` and `claims_rendered.tex` through writer even
     in this mode. That is expected here.
   - The provenance report must show the declared producer for every
     still-unlinked file.
2. Run `CLEW_REGISTER_MODE=write python scripts/register_claims.py`.
3. Run `clew verify --strict` and the S2 measurement
   (`scripts/claims/measure_s2_claim_coverage.py`, on PR #277's branch). The
   target is that every claim produced in step 3 is `verified`. Only cohort
   B/C claims remain `missing` or unregistered, by design.

### Step 5. Commit

- Regenerated evidence, `claims.json` and `claims_rendered.tex`.
- The S2 receipt.
- The env pins.

Commit them as one reviewed PR, not merged until a researcher has read the
data diff.

## Update after the writer 2.44.1 re-vendor (#279), 2026-11-25

#279 re-vendored the engine to scitex-writer 2.44.1. That release resolves
`\vclaim{<id>}` by the **real** claim id, underscores included, through
`v@claim@id@<id>`. The sanitised form that 2.32.1 needed no longer resolves.
This branch was updated on top of it by merge:

- **Cites.** Every `\vclaim` in `01_manuscript/contents` and
  `02_supplementary/contents` now uses the real claims.json id. That is 77
  cites, rewritten mechanically: each sanitised id maps to the unique
  claims.json id with the same sanitised form, with 0 collisions and 0
  unresolved. The rewrite included reverting this PR's own normalisation in
  the abstract and §6. `test_every_vclaim_cites_a_claims_json_id_verbatim`
  now requires each cited id to be a claims.json key verbatim. The
  `[TODO: capsule count, no producing output]` in the abstract is unchanged.
- **Private store and the compile guard.** 2.44's `render_claims` reads
  through scitex-clew. With `SCITEX_STORE_DSN` unset, that resolves to the
  fleet store `fleet-store-host:55432`, and the first compile copies
  claims.json into it and rewrites claims.json. Two changes address this:
  - `python -m scripts._store provision` idempotently creates the
    paper-scoped roles `paper_scitex_clew_owner` and `paper_scitex_clew_rw`
    (NOLOGIN), and `ywatanabe__cli` (LOGIN, member of the rw role). It also
    creates the database `paper_scitex_clew` on the private cluster
    (`/run/user/<uid>/stxpg`, port 55999). It then runs
    `scitex_dev.store.provision_store_acl` for the 8 clew stores and the
    writer annotations store, and verifies each with `inspect_store_acl` as
    `ywatanabe__cli`.
  - `make compile` passes that DSN by default and first runs
    `python -m scripts._store check`. The check refuses an unset or empty
    DSN, any `fleet-store-host` host, port 55432, and a DSN without an
    explicit host and port. The tests are in `tests/scripts/test_store_guard.py`.
- **Verification.**
  - `make compile` against the private store: 45 pages, **0** `[claim:`
    placeholders, and the one deliberate TODO.
  - Supplementary (`compile.sh -s`, same DSN): 27 pages, 0 placeholders.
  - Spot-checked values (PDF text vs committed claims.json): 35 trials,
    accuracy 1.00, 7 tamper types, 20.0× compression, 170/225 references,
    167M records, 0 contradicted, 3 levels, 56/36/47/27 formats, 49
    capsules, 98.5% / 100.0% / 90.0%, and 19/27 in the supplementary. All
    agree.
  - `claims_rendered.tex` is committed as the 2.44.1 engine's output. The
    compile's rewrite of `claims.json` (to the store's derived export),
    `claims.json.pre-clew`, `clew_rendered.tex`, `manuscript.tex`, the
    supplementary build and the word counts were reverted. The export had
    the same 46 ids and values.
- **Do not create `scitex_store_owner` / `scitex_rw` on the shared private
  cluster.** The first provisioning used those default names.
  `scitex_dev.store.requires_privileged_provisioning` looks them up in
  `pg_roles`, which is cluster-wide, so every database on 55999 became
  managed. Store() then refused to create tables in the harnesses' fresh
  per-run databases (`StoreProvisionError`), and 5 E2/E3/E5 integration
  tests failed.
  - The fix: the two roles were dropped, and the 5 tests passed again.
  - The store was re-provisioned under the paper-scoped
    `paper_scitex_clew_owner` / `paper_scitex_clew_rw`, which
    `provision_store_acl` accepts as `owner_role` / `writer_role`.
  - `ywatanabe__cli` opens the complete store with DML only.
  - `test_provisioning_never_uses_scitex_devs_cluster_wide_managed_role_names`
    pins this.
