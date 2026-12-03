# paper-scitex-clew — top-level dispatcher
#
# Standard targets per scientific-project skill leaves
# (~/proj/scitex-dev/src/scitex_dev/_skills/scientific/02_research-project_04_*).
#
#   make help             — list targets
#   make env-bootstrap    — install Python deps into the project venv
#   make data             — full dataset prep for all 3 cohorts
#   make data-a           — cohort A only (CORE-Bench, ~13 GB)
#   make data-b           — cohort B only (BixBench, ~5.6 GB)
#   make data-c           — cohort C only (BioMysteryBench preview, ~11 MB)
#   make verify           — out-of-band score every capsule run (all 3 cohorts)
#   make verify-a         — cohort A only (CORE-Bench scoring rules)
#   make verify-b         — cohort B only (BixBench str/range; llm pending)
#   make verify-c         — cohort C only (rubric pending)
#   make register-claims  — re-register all claims into Clew + render LaTeX
#   make paper-evidence   — re-run the scripts/paper/ producers + register every claim
#   make verify-paper     — whole-paper clew verify --strict against the private store
#   make compile          — build the manuscript PDF
#   make repro            — re-run end-to-end pipeline (data → claims → manuscript)
#   make eval             — run all hypothesis-checking experiments
#   make clean            — remove auto-generated outputs (keeps src/ + capsules/ symlinks)
#   make distclean        — also remove src/capsules_extracted/ and src/capsules/
#
# Cohort-A experiment runbook (each shells out to scripts/make/<name>.sh):
#   make restage-dataset  — re-stage the datasets (scitex-dataset==0.6.0 pinned)
#   make pairtest-scitex  — submit ONE scitex capsule (green-path smoke)
#   make run-cohort-a     — submit the full 90x2 paired wave (scitex + plain)
#   make score-cohort-a   — score the scitex-vs-plain arms
#   make check-skills     — confirm the scitexification skill loaded at boot
#   make stage-skills     — stage solver skills from the INSTALLED packages
#   make check-leaks      — lint solver-facing materials for task-specific terms
#                           (LEAK_PATHS="<project dir> ..." also scans staged solver projects)

SHELL := /bin/bash
.DEFAULT_GOAL := help

# The repo root is this Makefile's own directory, never the cwd: `make -f
# <checkout>/Makefile` from another directory still builds <checkout>. Must be
# read before any `include` changes MAKEFILE_LIST.
ROOT := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))
SCRIPTS := $(ROOT)/scripts
# A login profile's BASH_ENV may `cd` every non-interactive bash into some
# other checkout; recipe shells and the scripts they start must not inherit it.
unexport BASH_ENV

# ---- Checkout guard ------------------------------------------------------
# Refuses a build of this checkout started from inside a DIFFERENT git
# worktree of the same repository (scripts/make/checkout-guard.sh): the
# invoker almost certainly meant the checkout they are standing in. A cwd
# outside any git checkout, or in an unrelated repository, is allowed.
CHECKOUT_GUARD := bash $(ROOT)/scripts/make/checkout-guard.sh '$(ROOT)' '$(CURDIR)'

# ---- Private store guard (incident 3, docs/ENFORCEMENT.md) ---------------
# scitex-writer >= 2.44 renders claims through scitex-clew, which opens the
# store SCITEX_STORE_DSN names, or the FLEET store (fleet-store-host:55432) when
# it is unset, and copies claims.json into it. Every store-touching target
# therefore names this paper's private store (provisioned by
# `python -m scripts._store provision`) and runs $(STORE_GUARD) FIRST:
# `scripts._store check` refuses an unset DSN, fleet-store-host, port 55432, or
# a DSN without explicit host+port. An explicit SCITEX_STORE_DSN in the
# environment overrides the default and is checked the same way.
# tests/scripts/test_enforcement.py requires every Makefile target to be
# classified as store-touching (guard first) or store-free.
PAPER_STORE_SOCKET ?= /run/user/$(shell id -u)/stxpg
PAPER_STORE_DSN ?= postgresql://ywatanabe__cli@/paper_scitex_clew?host=$(PAPER_STORE_SOCKET)&port=55999
SCITEX_STORE_DSN ?= $(PAPER_STORE_DSN)
STORE_ENV := SCITEX_STORE_DSN='$(SCITEX_STORE_DSN)'

# ---- Paper interpreter (incident 13, docs/ENFORCEMENT.md) ----------------
# Every recipe that runs this repository's Python runs PAPER_PYTHON, never a
# bare `python3`: a host python3 carried an older scitex-writer and silently
# changed the compile outputs. Default: the pinned test venv (TEST_PY, built
# from requirements-dev.lock on first use). Override only with an interpreter
# synced from the same lock (CI: PAPER_PYTHON=$PWD/.venv/bin/python).
# PAPER_PY_CHECK builds the default venv if needed and fails unless the
# interpreter's scitex-writer is the pinned release. It runs inside
# $(STORE_GUARD) for store targets and as the `paper-python` prerequisite for
# the rest. The compile engine calls back into the same interpreter
# (SCITEX_WRITER_PYTHON) and finds clew/python3 on PAPER_BIN first.
PAPER_PYTHON ?= $(TEST_PY)
PAPER_BIN = $(patsubst %/,%,$(dir $(PAPER_PYTHON)))
PY = "$(PAPER_PYTHON)"
PAPER_ENV = PATH="$(PAPER_BIN):$$PATH" SCITEX_WRITER_PYTHON="$(PAPER_PYTHON)"
# No $(MAKE) in here: `make -n` must stay a dry run (make executes any recipe
# line that names $(MAKE), even under -n).
PAPER_PY_CHECK = $(if $(filter $(TEST_PY),$(PAPER_PYTHON)),{ $(TEST_ENV_SYNC); } >&2 &&) \
	cd $(ROOT) && $(PY) -m scripts._enforce paper-python
STORE_GUARD = $(CHECKOUT_GUARD) && $(PAPER_PY_CHECK) && cd $(ROOT) && $(STORE_ENV) $(PY) -m scripts._store check

.PHONY: check check-reports check-docs check-numbers check-evidence check-heldout check-store-entrypoints check-engine-drift \
        check-bundle check-local-paths check-tracked-files check-pdf check-build build-snapshot lint-ratchet lint-baseline solver-image paper-python
.PHONY: help env-bootstrap data data-a data-b data-c screen-batch2 download extract inventory \
        verify verify-a verify-b verify-c score-a \
        register-claims paper-evidence verify-paper evidence-bundle live-paper-bundle self-proof compile repro eval clean distclean \
        restage-dataset pairtest-scitex run-cohort-a score-cohort-a check-skills \
        stage-skills check-leaks export-public e2-probes e2-batch2 e3-faults e4-materials e4-dryrun e5-cost test test-env test-lock

help:
	@printf "paper-scitex-clew — make targets:\n\n"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		sort | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'

# ---- Environment ---------------------------------------------------------
# Installs the Python deps the dataset-prep scripts need into the same
# interpreter `scripts/cohorts/shared/lib/python_pin.sh` selects. Pin
# PY to override; otherwise the selector resolves /opt/venv-agent (bm043
# project venv) first, ~/.venv next, system python3 last.
env-bootstrap:  ## install huggingface_hub + datasets into the project venv
	@set -e; \
	ROOT="$(ROOT)"; REQUIRED_IMPORTS=""; \
	. $(SCRIPTS)/cohorts/shared/lib/python_pin.sh; \
	echo "[env-bootstrap] PY=$$PY"; \
	$$PY -m pip install --quiet --upgrade huggingface_hub datasets; \
	$$PY -c "import huggingface_hub, datasets; print(f'[env-bootstrap] huggingface_hub={huggingface_hub.__version__} datasets={datasets.__version__}')"

# ---- Test environment ----------------------------------------------------
# tests/ run in a project-pinned venv built from requirements-dev.lock (the
# solver image's SciTeX pins + pytest + host-side instrument deps), never on
# the host interpreter. The venv lives under /scratch keyed by the lock's
# sha256, so every worktree shares one venv per lock and a lock change builds
# a fresh one. PYTEST_ARGS passes extra pytest arguments.
TEST_LOCK := $(ROOT)/requirements-dev.lock
TEST_VENV_ROOT ?= /scratch/$(USER)/paper-scitex-clew-runs/test-venv
TEST_VENV = $(TEST_VENV_ROOT)/$(shell sha256sum $(TEST_LOCK) | cut -c1-12)
TEST_PY = $(TEST_VENV)/bin/python

test-lock:  ## recompile requirements-dev.lock from requirements-dev.in (+ solver-image pins)
	cd $(ROOT) && uv pip compile --python-version 3.12 --no-header \
		--override scripts/solver_image/agent-overrides.txt \
		requirements-dev.in -o requirements-dev.lock

TEST_ENV_SYNC = if [ ! -f "$(TEST_VENV)/.synced" ]; then \
	uv venv --quiet --clear --python 3.12 "$(TEST_VENV)" && \
	uv pip sync --quiet --python "$(TEST_PY)" "$(TEST_LOCK)" && \
	touch "$(TEST_VENV)/.synced"; fi

test-env:  ## create/sync the pinned test venv for requirements-dev.lock
	@set -e; $(TEST_ENV_SYNC); echo "[test-env] $(TEST_PY)"

test: test-env  ## run the full test suite in the pinned test venv
	cd $(ROOT) && "$(TEST_PY)" -m pytest $(ROOT)/tests $(PYTEST_ARGS)

paper-python:  ## build (default) and check PAPER_PYTHON: its scitex-writer must be the pinned release
	@$(PAPER_PY_CHECK)

# ---- Dataset prep (per-cohort + all) -------------------------------------
data: env-bootstrap data-a data-b data-c  ## prepare all 3 cohort datasets (auto-bootstraps env)

# Bespoke per-cohort scripts/cohorts/{a,b,c}/dataset/ retired 2026-06-13;
# standardization + leak-prevention + manifest live in scitex-dataset
# (download+mask+prepare). Thin caller: scripts/dataset/prepare_cohorts.sh.
data-a:  ## cohort A (CORE-Bench)
	bash $(SCRIPTS)/dataset/prepare_cohorts.sh a

data-b:  ## cohort B (BixBench)
	bash $(SCRIPTS)/dataset/prepare_cohorts.sh b

data-c:  ## cohort C (BioMysteryBench)
	bash $(SCRIPTS)/dataset/prepare_cohorts.sh c

# ---- Eligibility screening (criteria = config/eligibility/*.yaml) ----------
# The screening walk and every fact live in scitex-dataset (`<bench> screen`);
# the configs here hold the paper's criteria. Results: one JSON per config.
SCREEN_ROOT ?= /scratch/$(USER)/paper-scitex-clew-data/screen-batch2
SCREEN_OUT ?= $(ROOT)/docs/dev-runs/2026-11-19-eligibility-batch2
screen-batch2:  ## re-derive the batch-2 eligibility (4 configs) from upstream data
	bash $(SCRIPTS)/dataset/screen_eligibility.sh $(SCREEN_ROOT) $(SCREEN_OUT) \
	  $(ROOT)/config/eligibility/batch2-v1-corebench.yaml \
	  $(ROOT)/config/eligibility/batch2-v2-corebench.yaml \
	  $(ROOT)/config/eligibility/batch2-v3-corebench.yaml \
	  $(ROOT)/config/eligibility/batch2-v3-bixbench.yaml

# ---- Coarse verbs now alias to prepare (download+mask+manifest in one) ----
download: data  ## (alias) scitex-dataset prepare fetches + masks + stamps

extract:  ## no-op: scitex-dataset prepare handles extraction
	@echo "extract: handled by 'make data' (scitex-dataset prepare)"

inventory:  ## no-op: scitex-dataset emits .scitex/dataset/MANIFEST.yaml
	@echo "inventory: handled by 'make data' (scitex-dataset prepare)"

# ---- Out-of-band verifier (PR-VERIFIER) ----------------------------------
# Reads $PAPER_SCITEX_CLEW_ROOT/runs/cohort_<x>/<capsule_id>/data/results/claims.json
# for every capsule it finds, looks up oracle answers from
# $SCITEX_ORACLES_ROOT/<cohort_slug>/ (default $HOME/.scitex/oracles/),
# and writes runs/cohort_<x>/_summary.json. Host-side process — the
# agent never sees it.
verify: verify-a verify-b verify-c  ## run the out-of-band verifier for all 3 cohorts

verify-a:  ## verify cohort A capsule runs (writes runs/cohort_a/_summary.json)
	/opt/venv-agent/bin/python $(SCRIPTS)/cohorts/_shared/verify/verify.py --cohort A

verify-b:  ## verify cohort B capsule runs (writes runs/cohort_b/_summary.json)
	/opt/venv-agent/bin/python $(SCRIPTS)/cohorts/_shared/verify/verify.py --cohort B

verify-c:  ## verify cohort C capsule runs (writes runs/cohort_c/_summary.json)
	/opt/venv-agent/bin/python $(SCRIPTS)/cohorts/_shared/verify/verify.py --cohort C

# ---- Cohort-A arm comparison (one-shot post-wave scoring) -----------------
# Joins each run dir to the CORE-Bench oracle by REAL capsule id (resolved
# from for_solver/index.jsonl or the submission task_ids), so the modern
# capsule-001/002 dir names score correctly against answers.jsonl.
score-a:  ## score cohort A scitex-vs-plain arms (writes runs/cohort_a/_arm_compare.json)
	cd $(ROOT) && /opt/venv-agent/bin/python $(SCRIPTS)/calc_score.py --cohort A \
		--runs-root runs --arms cohort_a_scitex cohort_a_plain \
		--auto-discover --out runs/cohort_a/_arm_compare.json

# ---- Fleet launcher -------------------------------------------------------
# Removed 2026-05-24: the `make submit-{a,b,c,smoke}` targets routed to the
# bare-apptainer + sbatch runner (ADR-0007, PR #48), which has been deleted
# in favor of the forthcoming SAC-from-SAC launch mechanism. New targets
# will be added here once that mechanism's CLI surface is specified.

# ---- Cohort-A experiment runbook -----------------------------------------
# One target per scripts/make/<name>.sh. This is the memorable
# "to run the experiment, run `make <target>`" surface for the cohort-A
# scitex-vs-plain comparison. The heavy submit/stage steps run on
# Spartan (source spartan_preamble.sh first); score/check are host-safe.
# See each scripts/make/*.sh header for the exact command + prerequisites.
restage-dataset:  ## re-stage all cohort datasets (scitex-dataset==0.6.0 pinned)
	bash $(SCRIPTS)/make/restage-dataset.sh

pairtest-scitex:  ## submit ONE cohort-A scitex capsule (green-path smoke)
	bash $(SCRIPTS)/make/pairtest-scitex.sh

run-cohort-a:  ## submit the full 90x2 paired wave (scitex + plain, %6 concurrent)
	bash $(SCRIPTS)/make/run-cohort-a.sh

score-cohort-a:  ## score the cohort-A scitex-vs-plain arms
	bash $(SCRIPTS)/make/score-cohort-a.sh

check-skills:  ## confirm scitexification loaded at boot (newest scitex capsule)
	bash $(SCRIPTS)/make/check-skills.sh

# The solver's skills come from the agent venv INSIDE the runner image (the
# exact copies a solver is given), never from the host's own installs.
# The ONE solver image (scripts/solver_image), pinned by its tracked manifest.
SOLVER_IMAGE_MANIFEST := $(SCRIPTS)/solver_image/image.lock.json
RUNNER_IMAGE ?= $(shell $(PY) -c "import json;print(json.load(open('$(SOLVER_IMAGE_MANIFEST)'))['image_path'])")

solver-image:  ## build the solver image (SAC base at the pinned tag + /opt/venv-agent) and write image.lock.json
	bash $(SCRIPTS)/solver_image/build.sh

# Synthetic E2 probe projects (scripts/_batch_eval/probes): each runs in the
# solver image under strace, network none, fresh private store; E1 + E2 scored.
E2_PROBES_OUT ?= /scratch/$(USER)/paper-scitex-clew-runs/e2-probes
e2-probes:  ## run the synthetic E2 probe projects in the solver image; per-probe PASS/FAIL + minimality/size tables
	$(STORE_GUARD)
	cd $(ROOT) && $(STORE_ENV) $(PY) -m scripts._batch_eval probes --image $(RUNNER_IMAGE) --out-root $(E2_PROBES_OUT) $(if $(PROBES),--only $(PROBES),)

# E2 on the batch-2 A3 material (docs/dev-runs/2026-11-18-e2-replay-new-stack.md):
# replay each A3 run's @session scripts in the solver image, then score
# sufficiency, minimality (node ablation) and size. No LLM is involved.
E2_BATCH2_RUNS ?= /scratch/$(USER)/paper-scitex-clew-runs/2026-11-18-batch2
E2_BATCH2_OUT ?= /scratch/$(USER)/paper-scitex-clew-runs/e2-minimality-batch2
E2_BATCH2_LABEL ?= cur
e2-batch2:  ## replay the batch-2 A3 runs in the solver image; E1/E2 incl. minimality + size tables
	$(STORE_GUARD)
	cd $(ROOT) && $(STORE_ENV) $(PY) -m scripts._batch_eval replay $(E2_BATCH2_RUNS)/A3-* --image $(RUNNER_IMAGE) \
		--label $(E2_BATCH2_LABEL) --out-root $(E2_BATCH2_OUT) --minimality
	cd $(ROOT) && $(PY) -m scripts._batch_eval replay-table $(E2_BATCH2_OUT) --labels $(E2_BATCH2_LABEL)
	cd $(ROOT) && $(PY) -m scripts._batch_eval minimality-table $(E2_BATCH2_OUT) --prefix $(E2_BATCH2_LABEL)-

# E3 planted faults (scripts/_fault_eval): each project is built once in the
# solver image (fresh private store), copied per fault/control into its own
# sandbox + cloned store, planted, verified (`clew verify --strict` + chain /
# slice) and scored against what was planted. Seed recorded in every plan.
E3_OUT ?= /scratch/$(USER)/paper-scitex-clew-runs/e3-faults
E3_SEED ?= 20261118
E3_PER_CLASS ?= 3
E3_BATCH ?= /scratch/$(USER)/paper-scitex-clew-runs/2026-11-18-batch2
E3_PROBES ?= dash_c exec_code external_input external_missing nb_plain_read nb_plain_read_argvreset \
	nb_run_script nb_stxio nb_stxio_argvreset nonvcs_layout rundir_claim symlinks third_party
E3_RUNS ?= $(foreach p,1 2 3 4,$(foreach r,1 2 3,A3-p$(p)-r$(r)))
E3_SOURCES ?= $(foreach p,$(E3_PROBES),probe:$(p)) $(foreach r,$(E3_RUNS),run:$(E3_BATCH)/$(r))
e3-faults:  ## E3: plant faults in copies of completed projects; per-class detection/localisation/false-alarm table
	$(STORE_GUARD)
	cd $(ROOT) && $(STORE_ENV) $(PY) -m scripts._fault_eval run --image $(RUNNER_IMAGE) --out-root $(E3_OUT) \
		--seed $(E3_SEED) --per-class $(E3_PER_CLASS) $(E3_ARGS) $(E3_SOURCES)

# E4 readability (scripts/_read_eval): E3 planted copies become reader items
# with two packets each (the live-paper reviewer export over Clew's evidence
# vs raw project files + logs), re-made in the tracked solver image; a seeded
# within-item crossover; SAC specs per unit (launched only by `launch`);
# oracle/random dry-run readers validate the scoring.
E4_E3_ROOT ?= /scratch/$(USER)/paper-scitex-clew-runs/e3-faults-clew030
E4_OUT ?= /scratch/$(USER)/paper-scitex-clew-runs/e4-dev-review034
E4_SEED ?= 20261118
E4_READERS ?= 4
# The packet guard imports scitex-dataset (>= 0.12.0), from PAPER_PYTHON.
e4-materials:  ## E4: reader items (review-export + raw packets) from E3 copies, crossover design, SAC specs (no launch)
	$(STORE_GUARD)
	cd $(ROOT) && $(STORE_ENV) $(PY) -m scripts._read_eval materials --e3-root $(E4_E3_ROOT) --out $(E4_OUT) \
		--seed $(E4_SEED) $(E4_ARGS)
	cd $(ROOT) && $(PY) -m scripts._read_eval design --materials $(E4_OUT) --readers $(E4_READERS) --seed $(E4_SEED)
	cd $(ROOT) && $(PY) -m scripts._read_eval specs --materials $(E4_OUT)
e4-dryrun:  ## E4: score every unit with the oracle and the random dry-run readers (scitex-stats from the test venv)
	$(STORE_GUARD)
	cd $(ROOT) && export $(STORE_ENV) && for r in oracle random; do $(PY) -m scripts._read_eval dryrun --materials $(E4_OUT) \
		--reader $$r --seed $(E4_SEED) || exit 1; done
	cd $(ROOT) && $(PY) -m scripts._read_eval calibrate --materials $(E4_OUT) --seeds 200

# E5 cost (scripts/_cost_eval): recording overhead (same steps under full /
# noaudit / noclew (SCITEX_CLEW_CAPTURE=0) / plain, fresh copy + fresh private store per unit, seeded
# random order, warm-ups discarded) and per-claim verification cost vs slice
# and project size on E3-style builds. Tables -> $(E5_OUT)/table.md.
E5_OUT ?= /scratch/$(USER)/paper-scitex-clew-runs/e5-cost
E5_SEED ?= 20261118
E5_REPEATS ?= 5
E5_JOBS ?= 4
E5_SYNTH_OVERHEAD ?= N10-K1-small N100-K1-small N1000-K1-small N10-K1-large N100-K1-large N1000-K1-large \
	N100-K10-small N1000-K10-large
E5_SYNTH_VERIFY ?= N10-K1-small N100-K1-small N1000-K1-small N100-K10-small N1000-K10-small N1000-K100-small \
	N10-K1-large N100-K1-large N1000-K10-large
E5_PROBES ?= $(E3_PROBES) minimal_decoy
E5_RUNS ?= $(E3_RUNS)
E5_REAL ?= $(foreach p,$(E5_PROBES),probe:$(p)) $(foreach r,$(E5_RUNS),run:$(E3_BATCH)/$(r))
# Baseline cross-check: `noclew` is Clew's own switch (SCITEX_CLEW_CAPTURE=0);
# on this subset the former stub baseline (`noclewstub`) is measured too.
E5_STUBCHECK ?= synth:N10-K1-small synth:N1000-K1-small synth:N100-K10-small probe:dash_c probe:nb_stxio \
	probe:minimal_decoy run:$(E3_BATCH)/A3-p2-r3 run:$(E3_BATCH)/A3-p3-r1
e5-cost:  ## E5: recording overhead (wall/CPU/RSS/storage, median+IQR) and verify cost vs slice/project size
	$(STORE_GUARD)
	cd $(ROOT) && $(STORE_ENV) $(PY) -m scripts._cost_eval overhead --image $(RUNNER_IMAGE) --out-root $(E5_OUT)/overhead \
		--seed $(E5_SEED) --repeats $(E5_REPEATS) --jobs $(E5_JOBS) $(E5_ARGS) \
		$(foreach s,$(E5_SYNTH_OVERHEAD),synth:$(s)) $(E5_REAL)
	cd $(ROOT) && $(PY) -m scripts._cost_eval overhead --image $(RUNNER_IMAGE) --out-root $(E5_OUT)/overhead \
		--seed $(E5_SEED) --repeats $(E5_REPEATS) --jobs $(E5_JOBS) $(E5_ARGS) \
		--extra-conditions noclewstub $(E5_STUBCHECK)
	cd $(ROOT) && $(PY) -m scripts._cost_eval verify --image $(RUNNER_IMAGE) --out-root $(E5_OUT)/verify \
		--seed $(E5_SEED) --repeats $(E5_REPEATS) --jobs $(E5_JOBS) $(E5_VERIFY_ARGS) \
		$(foreach s,$(E5_SYNTH_VERIFY),synth:$(s)) $(E5_REAL)
	cd $(ROOT) && $(PY) -m scripts._cost_eval table $(E5_OUT)/overhead $(E5_OUT)/verify > $(E5_OUT)/table.md

stage-skills: paper-python  ## stage solver skills from /opt/venv-agent in the runner image (fail loud)
	$(PY) $(SCRIPTS)/harness/stage_skills.py --image $(RUNNER_IMAGE)

check-leaks: stage-skills  ## pre-launch: solver-facing text must carry no benchmark/capsule/dataset/project names
	$(PY) $(SCRIPTS)/cohorts/_shared/verify/lint_solver_leaks.py --repo-root $(ROOT) $(foreach p,$(LEAK_PATHS),--path $(p))

# ---- Public mirror ---------------------------------------------------------
# One-way export of origin/develop to the public mirror declared in
# (scitex-git >= 0.4.2; each export lands through a merged PR, push_via: pr)
# .scitex/git/publish.yaml (README "Public mirror"). `scitex-git mirror export`
# refuses to commit on any scan finding. PAPER_PYTHON is passed through for
# the config's leak check (make check-leaks inside the exported tree).
PUBLIC_REPO ?= scitex-ai/paper-scitex-clew-public
PUBLIC_WORK ?= $(ROOT)/GITIGNORED/public-export
SCITEX_GIT ?= scitex-git
TAG ?=

export-public: paper-python  ## export origin/develop to the public mirror (TAG=paper-vX.Y), scan, commit, push
	rm -rf $(PUBLIC_WORK) && mkdir -p $(PUBLIC_WORK)
	git -C $(ROOT) fetch -q origin develop --tags
	gh repo clone $(PUBLIC_REPO) $(PUBLIC_WORK)/clone -- -q
	PAPER_PYTHON="$(PAPER_PYTHON)" $(SCITEX_GIT) mirror export --project $(ROOT) \
		--out $(PUBLIC_WORK)/tree --public-clone $(PUBLIC_WORK)/clone $(if $(TAG),--tag $(TAG)) --push --yes

# ---- Manuscript / claims --------------------------------------------------
# The registrar and the scripts/paper/ producers both run on PAPER_PYTHON
# (pinned scitex-writer and scitex-clew; see "Paper interpreter" above).
PAPER_PRODUCERS := summarise_e1_e2_slices summarise_e1_inspection summarise_e3_claims summarise_e5_cost summarise_noharm

register-claims:  ## re-register experiment summaries into the Clew chain (private store only)
	$(STORE_GUARD)
	cd $(ROOT) && $(STORE_ENV) $(PY) $(SCRIPTS)/register_claims.py

# The manuscript's evidence from scratch in THIS checkout: clew scopes its
# record by checkout (.scitex/clew/project-id, not committed) and keys files
# by absolute path, so a fresh checkout has no lineage until its producers
# run. Each producer is an @stx.session script that reads an archived
# development run (config/DEV_RUNS.yaml); no experiment is repeated. Fig. 1's
# slice is read from the store, so the running-example claim is registered
# before it, and every claim is registered last. The LAST step re-exports
# the committed evidence bundle (EXPORT_EVIDENCE_BUNDLE below): the producers
# rewrite files the bundle pins, so the bundle is stale until it is
# re-exported, and `make check-bundle` (CI repo-checks) refuses a stale one.
paper-evidence:  ## re-run the scripts/paper/ producers under @stx.session (private store), register every claim, re-export the evidence bundle
	$(STORE_GUARD)
	cd $(ROOT) && export $(STORE_ENV) && for p in $(PAPER_PRODUCERS); do \
		$(PY) $(SCRIPTS)/paper/$$p.py || exit 1; done
	cd $(ROOT) && $(STORE_ENV) $(PY) $(SCRIPTS)/register_claims.py --only paper_e3_faults_states
	cd $(ROOT) && $(STORE_ENV) $(PY) $(SCRIPTS)/paper/summarise_fig1_slice.py
	cd $(ROOT) && $(STORE_ENV) $(PY) $(SCRIPTS)/paper/plot_fig1_running_example.py
	cd $(ROOT) && $(STORE_ENV) $(PY) $(SCRIPTS)/register_claims.py
	$(EXPORT_EVIDENCE_BUNDLE)

# Whole-paper `clew verify --strict` against the private store. clew's JSON is
# saved to VERIFY_PAPER_JSON (machine-readable: one outcome per claim); the
# state table and every claim that is not OK are printed, and the target
# exits with clew's own code. CLEW is the clew CLI beside PAPER_PYTHON.
CLEW ?= $(PAPER_BIN)/clew
VERIFY_PAPER_JSON ?= $(ROOT)/GITIGNORED/verify-paper.json
verify-paper:  ## whole-paper clew verify --strict (private store); JSON -> VERIFY_PAPER_JSON, state table on stdout
	$(STORE_GUARD)
	@mkdir -p "$(dir $(VERIFY_PAPER_JSON))"
	cd $(ROOT) && $(STORE_ENV) $(CLEW) verify --strict --json > "$(VERIFY_PAPER_JSON)"; rc=$$?; \
		$(PY) -m scripts._enforce verify-paper "$(VERIFY_PAPER_JSON)"; vp=$$?; \
		echo "[verify-paper] clew exit $$rc; JSON: $(VERIFY_PAPER_JSON)"; \
		[ $$rc -eq 0 ] && [ $$vp -eq 0 ]

# The evidence bundle that ships with the repository (Box 1, "Without the
# store"): `clew bundle export` from this checkout's record, `clew bundle
# verify` against the checkout, then the store-free freshness check
# (check-bundle). The project root is passed explicitly, never resolved from
# the cwd or git. `make paper-evidence` runs this as its last step; run
# `make evidence-bundle` alone only when the store already holds the current
# runs. Commit the bundle together with the files it pins: `make check` (CI
# repo-checks) fails on a stale bundle, and `make self-proof` verifies it
# against a fresh clone.
EVIDENCE_BUNDLE := $(ROOT)/.scitex/clew/evidence-bundle.json
define EXPORT_EVIDENCE_BUNDLE
cd $(ROOT) && $(STORE_ENV) $(CLEW) bundle export --project-root "$(ROOT)" --out "$(EVIDENCE_BUNDLE)"
	cd $(ROOT) && $(STORE_ENV) $(CLEW) bundle verify "$(EVIDENCE_BUNDLE)" --project-root "$(ROOT)"
	cd $(ROOT) && $(PY) -m scripts._enforce evidence-bundle
endef
evidence-bundle:  ## re-export .scitex/clew/evidence-bundle.json from the store (private store only) and verify it
	$(STORE_GUARD)
	$(EXPORT_EVIDENCE_BUNDLE)

# Live Paper bundle for hosting (e.g. a private Hub project): the compiled PDF
# plus Clew's exported claims and evidence report (scitex-live-paper contract),
# so the host reads files and never this paper's private store. Run after
# `make compile` (and `make paper-evidence` on a fresh checkout).
# pdf-anchors.json is the page and box of every \vclaim, written by the compile
# beside the PDF (manuscript.pdf-anchors.json); the reader ignores it unless
# its pdf_sha256 is the bundled PDF's, so a mismatch fails here instead.
LIVE_PAPER_BUNDLE ?= $(ROOT)/GITIGNORED/live-paper-bundle
MANUSCRIPT_PDF := $(ROOT)/paper/01_manuscript/manuscript.pdf
MANUSCRIPT_ANCHORS := $(ROOT)/paper/01_manuscript/manuscript.pdf-anchors.json
live-paper-bundle:  ## Live Paper bundle: manuscript.pdf + pdf-anchors.json + clew export-claims/export-evidence (private store) -> LIVE_PAPER_BUNDLE
	$(STORE_GUARD)
	@test -f "$(MANUSCRIPT_PDF)" || { echo "[live-paper-bundle] run make compile first"; exit 1; }
	@test -f "$(MANUSCRIPT_ANCHORS)" || { echo "[live-paper-bundle] no $(MANUSCRIPT_ANCHORS): recompile (the engine writes it)"; exit 1; }
	@grep -q "\"pdf_sha256\": \"$$(sha256sum "$(MANUSCRIPT_PDF)" | cut -d' ' -f1)\"" "$(MANUSCRIPT_ANCHORS)" \
		|| { echo "[live-paper-bundle] $(MANUSCRIPT_ANCHORS) is not for this manuscript.pdf: recompile"; exit 1; }
	@rm -rf "$(LIVE_PAPER_BUNDLE)" && mkdir -p "$(LIVE_PAPER_BUNDLE)"
	cp -f "$(MANUSCRIPT_PDF)" "$(LIVE_PAPER_BUNDLE)/manuscript.pdf"
	cp -f "$(MANUSCRIPT_ANCHORS)" "$(LIVE_PAPER_BUNDLE)/pdf-anchors.json"
	cd $(ROOT) && $(STORE_ENV) $(CLEW) export-claims --path "$(LIVE_PAPER_BUNDLE)/claims.json" --no-read-only
	cd $(ROOT) && $(STORE_ENV) $(CLEW) export-evidence --out "$(LIVE_PAPER_BUNDLE)/evidence-report.json"
	printf 'stage: draft\n' > "$(LIVE_PAPER_BUNDLE)/state.yaml"
	@if [ -f "$(SELF_PROOF_RECEIPT)" ]; then \
		cp -f "$(SELF_PROOF_RECEIPT)" "$(LIVE_PAPER_BUNDLE)/self-proof.json"; \
		echo "[live-paper-bundle] self-proof receipt: $(SELF_PROOF_RECEIPT)"; \
	else echo "[live-paper-bundle] no self-proof receipt ($(SELF_PROOF_RECEIPT)); run make self-proof"; fi
	@echo "[live-paper-bundle] $(LIVE_PAPER_BUNDLE)"

# Self-proof: everything Box 1 promises, from nothing. Clones SELF_PROOF_REF
# into a new directory on /scratch, starts a THROWAWAY PostgreSQL cluster
# (socket-only; never 55432 or 55999), runs paper-evidence, verify-paper,
# compile (manuscript + supplementary) and the Box 1 commands in the clone,
# compares every regenerated claim value with the committed ones, writes
# SELF_PROOF_OUT/self-proof.json + self-proof.md, and removes the cluster and
# the clone. It never touches this checkout's store; the nested targets run
# $(STORE_GUARD) against the throwaway DSN. scripts/make/self-proof.sh lists
# the other knobs (SELF_PROOF_REPO, SELF_PROOF_PORT, SELF_PROOF_KEEP, ...).
SELF_PROOF_REF ?= develop
SELF_PROOF_OUT ?= $(ROOT)/GITIGNORED/self-proof
SELF_PROOF_RECEIPT ?= $(SELF_PROOF_OUT)/self-proof.json
self-proof:  ## re-derive every claim from a fresh clone of SELF_PROOF_REF with a throwaway store -> SELF_PROOF_OUT/self-proof.json
	SELF_PROOF_REF='$(SELF_PROOF_REF)' SELF_PROOF_OUT='$(SELF_PROOF_OUT)' bash $(SCRIPTS)/make/self-proof.sh '$(ROOT)'

# The vendored engine also reads SCITEX_WRITER_PROJECT_ROOT / PROJECT_ROOT
# from the environment before its own location; pin both to this checkout so
# a value exported for another checkout cannot redirect the build.
WRITER_ENV := SCITEX_WRITER_PROJECT_ROOT='$(ROOT)/paper' PROJECT_ROOT='$(ROOT)/paper'
# The pre-build snapshot lives in THIS checkout (GITIGNORED/), not in a
# shared /tmp path: two checkouts compiling at once each compare against
# their own snapshot, so one build's snapshot cannot be overwritten by
# another's ("HEAD moved during the build"). It must outlive `compile`
# because `check-pdf` compares against it afterwards.
BUILD_SNAPSHOT ?= $(ROOT)/GITIGNORED/build-snapshot.json

# COMPILE_TYPE: compile.sh's document type: -m (manuscript, default), -s
# (supplementary), or all (the supplementary first, then the manuscript, so
# cross-references between them resolve).
COMPILE_TYPE ?= -m
compile:  ## build the PDF(s) (COMPILE_TYPE=-m|-s|all; paper -> .scitex/writer) against the private store only
	$(STORE_GUARD)
	@mkdir -p "$(dir $(BUILD_SNAPSHOT))"
	cd $(ROOT) && $(PY) -m scripts._enforce build-snapshot $(BUILD_SNAPSHOT)
	cd $(ROOT)/paper && $(WRITER_ENV) $(STORE_ENV) $(PAPER_ENV) bash $(ROOT)/paper/compile.sh $(COMPILE_TYPE) -p='$(ROOT)/paper'
	cd $(ROOT) && $(PY) -m scripts._enforce build-compare $(BUILD_SNAPSHOT)

# ---- Enforcement checks (docs/ENFORCEMENT.md; levels: config/enforcement.yaml)
# Each prints file:line findings and exits 1 only at level `error`.
check: check-reports lint-ratchet  ## run every repo check (CI: repo-checks + lint-ratchet jobs)

check-reports: check-numbers check-evidence check-heldout check-store-entrypoints check-engine-drift check-bundle check-docs check-local-paths check-tracked-files  ## the enforcement reports (CI job repo-checks)

check-numbers: paper-python  ## numeric literals typed into the built manuscript prose (not \vclaim)
	cd $(ROOT) && $(PY) -m scripts._enforce numbers

check-evidence: paper-python  ## claims.json evidence with no recorded session / producer / allowlist reason
	cd $(ROOT) && $(PY) -m scripts._enforce evidence

check-heldout: paper-python  ## development files that name held-out cohort material
	cd $(ROOT) && $(PY) -m scripts._enforce heldout

check-store-entrypoints: paper-python  ## Python entry points that open a store without the private-store guard
	cd $(ROOT) && $(PY) -m scripts._enforce store-entrypoints

check-engine-drift: paper-python  ## vendored writer engine version == pinned scitex-writer
	cd $(ROOT) && $(PY) -m scripts._enforce engine-drift

check-bundle: paper-python  ## committed evidence bundle pins == the checkout's files (store-free; fix: make paper-evidence)
	cd $(ROOT) && $(PY) -m scripts._enforce evidence-bundle

check-docs: paper-python  ## broken relative links in tracked Markdown (runs on docs-only PRs too)
	cd $(ROOT) && $(PY) -m scripts._enforce docs-links

check-local-paths: paper-python  ## build-host paths (home/scratch/tmp/worktree) in tracked compile outputs
	cd $(ROOT) && $(PY) -m scripts._enforce local-paths

check-tracked-files: paper-python  ## tracked files missing from the working tree (a build may regenerate an output, never delete one)
	cd $(ROOT) && $(PY) -m scripts._enforce tracked-missing

check-pdf: paper-python  ## after a compile: [claim:...] / ?? / TODO in the PDFs + tracked files unchanged
	cd $(ROOT) && $(PY) -m scripts._enforce pdf
	cd $(ROOT) && $(PY) -m scripts._enforce build-compare $(BUILD_SNAPSHOT)

check-build: compile check-pdf  ## compile and prove the build left tracked sources unchanged

build-snapshot: paper-python  ## record tracked-file state before a build (BUILD_SNAPSHOT=path)
	@mkdir -p "$(dir $(BUILD_SNAPSHOT))"
	cd $(ROOT) && $(PY) -m scripts._enforce build-snapshot $(BUILD_SNAPSHOT)

# scitex-dev linter as a shrink-only ratchet (config/lint-baseline.json is
# debt to burn down; see docs/ENFORCEMENT.md). LINT_BIN is the bin dir
# whose scitex-dev runs (default and CI: the pinned test venv).
LINT_BIN ?= $(PAPER_BIN)/
lint-ratchet: paper-python  ## fail on any scitex-dev error count above config/lint-baseline.json
	cd $(ROOT) && PATH="$(LINT_BIN):$$PATH" $(PY) -m scripts._enforce lint-check

lint-baseline: paper-python  ## lower config/lint-baseline.json to the current counts (refuses to raise any)
	cd $(ROOT) && PATH="$(LINT_BIN):$$PATH" $(PY) -m scripts._enforce lint-update

# ---- Pipelines -----------------------------------------------------------
repro: data register-claims compile  ## end-to-end reproduction (data → claims → PDF)

eval:  ## run hypothesis-checking experiments (placeholder — wire as H1+H2 land)
	@echo "[eval] stub — wire to scripts/clew_demos/ + scripts/cohorts/*/run.py"

# ---- Cleanup -------------------------------------------------------------
clean:  ## remove auto-generated outputs (keep src/ + capsules/ symlinks)
	find $(ROOT)/scripts -type d -name "*_out" -prune -exec rm -rf {} +
	find $(ROOT)/scripts -type d -name "_out" -prune -exec rm -rf {} +
	rm -rf $(ROOT)/.coverage $(ROOT)/logs/

distclean: clean  ## also remove extracted capsules and downloaded raw artefacts
	rm -rf $(ROOT)/data/cohort_*/src/capsules_extracted
	rm -rf $(ROOT)/data/cohort_*/src/_unzipped
	@echo "Note: did NOT remove src/capsules/ tarballs — re-running download is expensive."
	@echo "      Use 'rm -rf data/cohort_*/src/capsules' manually if you really want that."

# EOF
