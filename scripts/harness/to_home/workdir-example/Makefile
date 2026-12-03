# Minimal SciTeX research-project Makefile (clean-DAG pattern).
#
# IMPORTANT: do NOT set `SHELL := /bin/bash` — it breaks @stx.session
# under make (scitexification pre-flight rule).
#
# `make tutorial` / `make solve` run the agent pipeline top-to-bottom.
# clean-clew wipes the Clew store first so every run starts from an
# empty DAG (independent, reproducible).

ROOT := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))

.PHONY: all tutorial solve clean-clew clean

all: solve

## tutorial — alias for solve; run this FIRST to learn the idiom.
tutorial: solve

## solve — the AGENT pipeline (Clew-tracked). Each stage is its own
## @stx.session; stage 1 grounds the claim, stage 2 draws the figure.
solve: clean-clew
	python3 $(ROOT)/scripts/agent/01_compute_and_claim.py
	python3 $(ROOT)/scripts/agent/02_make_figure.py
	@echo "DONE — see scripts/agent/01_compute_and_claim_out/ (answers.json + eval_scores.json) and .../02_make_figure_out/accuracy.png"

clean-clew:
	rm -f $(ROOT)/.scitex/clew/runtime/clew.db $(ROOT)/.scitex/clew/runtime/db.sqlite

clean: clean-clew
	find $(ROOT)/scripts -type d -name "*_out" -prune -exec rm -rf {} +
