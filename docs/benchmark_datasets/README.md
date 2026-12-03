# Benchmark Datasets — Cohort Comparison

Three benchmarks are tracked here. Format follows `00_template.md`.
The figures below are empirically verified (2026-05-02) — see each cohort's
dedicated file and `bixbench_kernelspec_audit.csv` for derivations.

| ID | Name | Source | Scale | Status |
|----|------|--------|-------|--------|
| A | [CORE-Bench](01_core_bench.md) | princeton.edu | 90 capsules × 3 tiers = 270 tasks; 49 Python / 41 R | smoke PASSED on Spartan; methodology run not yet started |
| B | [BixBench](02_bixbench.md) | HF `futurehouse/BixBench` (public) | 54 capsules / 205 Q (jsonl); 16 Python / 22 R / 16 data-only | smoke PASSED; methodology run **stalled** — bix-1 is R, not Python |
| C | [BioMysteryBench](03_biomysterybench.md) | HF `Anthropic/BioMysteryBench-{preview,full}` | 99 expert-written Q (full, gated); 5 Q (preview, public) | preview accessible; full-set access pending Anthropic approval |

## Cross-cohort comparison

| Field | A · CORE-Bench | B · BixBench | C · BioMysteryBench |
|---|---|---|---|
| **Items** | 90 capsules / 270 tasks | 54 capsules / 205 Q (jsonl); 64 zips on HF | 99 Q (full); 5 Q (preview) |
| **Languages** | Python 49, R 41 (capsule-level) | Python 16, R 22, data-only 16 (within 54-capsule benchmark) | Container-agnostic; Python+R via conda/bioconda |
| **Total size on disk** | ~38 MB/capsule sample (60 MB extracted) → ~10–50 GB envelope all-90 | **5.6 GB** all 64 HF zips (verified) | preview ~MB; full unknown (gated) |
| **License** | MIT (driver); per-capsule from upstream | Apache-2.0 (driver); HF dataset has no license tag | No license tag in either HF card; blog-only |
| **Access status** | Public; train+test JSONs in repo (test gpg-encrypted, password `reproducibility`); capsule tarballs from princeton.edu | Public on HF (`gated=False`); jsonl in repo | Preview public; full **gated=manual** — our token NOT authorized |
| **Question eval modes** | Numeric: 95% prediction interval (3-run mean ± t-tolerance); String: case-insensitive exact; List: equality; Vision: separate scoring | `str_verifier` (61), `range_verifier` (61), `llm_verifier` (83) | Binary all-or-nothing rubric (no partial credit) |
| **Methodology-run status** | Not started; smoke OK | Stalled at bix-1 (R kernel); 16 Python capsules unblocked | Not started; preview-5 unblocked, full pending |
| **Per-capsule methodology cost (rough)** | 10–60 min compute + Docker build per capsule (varies wildly with model size); ~60 MB–1 GB disk | 10–30 min compute per Python capsule (~50–500 MB disk each); R capsules need additional R-capable container build (~30–60 min one-off) | Unknown until access granted; allowed_domains imply heavy NCBI/Ensembl/UCSC egress; container build ~30–60 min |

## Why three cohorts (one paragraph)

CORE-Bench tests whether Clew adds verification value on top of *already-reproducible*
code. BixBench tests whether `scitex-notebook` can compile real published bioinformatics
notebooks (or build them from data) into hash-pinned re-executions. BioMysteryBench tests
whether Clew can convert "the model got the right answer" into "the model's trajectory
is verifiable" — directly answering the bimodal-vs-brittle reproducibility-crisis pattern
Anthropic surfaced in their own analysis. The three together cover *script* (A),
*notebook* (B), and *agentic-bioinformatics* (C) workflows.

## Derived artifacts in this directory

- `bixbench_kernelspec_audit.csv` — per-capsule kernelspec audit (64 rows: short_id, capsule_uuid, kernel_name, kernel_display, notebook_path, n_cells, n_code_cells)

Cohort inventories (under `data/cohort_*_inventory/`) are not redistributed
here; they remain in the project's `data/` tree (Cohort A inventory unchanged;
Cohort B inventory updated 2026-05-02 with `kernel_name`, `kernel_display`,
`n_cells`, `n_code_cells` per capsule).
