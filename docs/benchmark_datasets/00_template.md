# Benchmark Dataset Description — Template

Use this schema for every cohort entry under `BENCH_MARK_DATASETS/`. Keeps the three datasets directly comparable when we draft the methods/discussion text and decide what to include in the paper.

## 1. Identity

Name, short ID used in this paper, source URL, host (PyPI / HF / institutional / git), license, citation (DOI / arXiv / blog), and release year.

## 2. Scale

Total items (capsules / questions / tasks), per-item structure, languages and runtimes, approximate per-item disk size, and total cohort size on disk.

## 3. Task Design

What the agent is asked to do, what container or tool access is provided, and the expected output format.

## 4. Ground-Truth Methodology

Source of truth, verification mechanism, what is explicitly excluded (e.g., scientists' subjective conclusions), and any solvability stratification (e.g., human-solvable vs human-difficult).

## 5. Reproducibility Properties

Determinism of the reference solution, brittleness profile (single-shot accuracy vs N-of-5 distribution if reported), and the pre-existing artifact chain (logs, lab notebooks, PCR results).

## 6. Fit to SciTeX-Clew

What this cohort tests for the paper, why it strengthens or weakens the thesis, what Clew adds beyond the benchmark's own grading, and which failure modes our methodology should expose.

## 7. Status (this paper)

Inventory file, smoke status, methodology run status, and current blockers.

## 8. Open Questions

Unresolved decisions specific to this cohort, written as full sentences.
