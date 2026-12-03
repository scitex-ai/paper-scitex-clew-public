# Related benchmarks: AI for science, reproduction and peer review

A dated reference list for the manuscript's Discussion ("AI reproducibility benchmarks") and the
evaluation protocol (post-freeze material). Every entry was read from the URL given, accessed
2026-12-03. "Not stated" means that the page read does not give the item. A licence of an arXiv
*paper* is not the licence of the benchmark's *data*, so the two are listed separately where known.
Check each repository's LICENSE before use.

This file is project-side documentation. It is not solver-facing material and must not be copied or
linked into anything given to solver or reader agents (see `AGENTS.md`, "Leak hygiene").

## 1. AI-for-science and reproduction benchmarks

What a benchmark measures:
- **R**: reproduction of published results, or judging whether they reproduce.
- **P**: the process, through recorded traces or replay.
- **A**: task accuracy only.

| Benchmark | Task | Size | Licence (data / code) | First released (latest update) | Measures | Source |
|---|---|---|---|---|---|---|
| CORE-Bench | Reproduce results of published code capsules and answer questions about them | 270 tasks from 90 papers | Not stated on the page | 2024-09 | R | https://arxiv.org/abs/2409.11363 |
| CORE-Bench Hard on the Holistic Agent Leaderboard | Leaderboard for the hard tier | — | — | Declared solved: 77.8 % auto-graded, 95.5 % with manual validation (Claude Code + Opus 4.5) | R | https://hal.cs.princeton.edu/corebench_hard |
| BixBench | Bioinformatics analysis questions on data capsules | 53 analytical scenarios (paper version); counts differ between versions | Not stated on the page | 2025-03 | A | https://arxiv.org/abs/2503.00096 |
| ScienceAgentBench | Write a program for a data-driven discovery task | 102 tasks from 44 publications, 4 disciplines | Code MIT; most tasks CC BY 4.0, six keep upstream licences | 2024-10 (verified split 2026-04-30) | A | https://github.com/OSU-NLP-Group/ScienceAgentBench |
| DiscoveryBench | Data-driven hypothesis discovery | Real and synthetic tasks (counts not stated on the repository page) | Not stated on the page | 2024-07 | A | https://github.com/allenai/discoverybench |
| AstaBench | Suite across the scientific research process | 2400+ problems | Paper CC BY 4.0 | 2025-10 (v2 2026-04) | A | https://arxiv.org/abs/2510.21652 |
| MLE-bench | Kaggle machine-learning engineering | 75 competitions (Lite: 22) | Not stated on the page | Paper arXiv 2410.07095; leaderboard closed to new submissions 2026-04-24 | A | https://github.com/openai/mle-bench |
| PaperBench | Replicate ICML 2024 papers from scratch; rubric graded by an LLM judge | 20 papers | Not stated on the page | 2025-04 | R | https://arxiv.org/abs/2504.01848 |
| LABBench2 | Biology research tasks, mostly open response | 1,892 tasks, 11 categories | CC BY-SA 4.0 (dataset card) | 2026-04 | A | https://huggingface.co/datasets/EdisonScientific/labbench2 |
| REPRO-Bench | Judge the reproducibility of a social-science paper from its PDF and replication package | 112 papers with public reproduction reports | Not stated on the page | 2025-07 | R | https://arxiv.org/abs/2507.18901 |
| PaperRepro (REPRO-Bench-S) | Multi-agent reproducibility assessment; refines REPRO-Bench into REPRO-Bench-S | — | Paper CC BY 4.0 | 2026-02 | R | https://arxiv.org/abs/2603.00058 |
| PRBench | End-to-end reproduction of physics papers | 30 tasks, 11 subfields | Paper CC BY 4.0 | 2026-03 | R | https://arxiv.org/abs/2603.27646 |
| AutoMat | Claim-level reproduction in computational materials science | Not stated on the abstract page | Not stated | 2026-05 (v2 2026-09) | R | https://arxiv.org/abs/2605.00803 |
| NatureBench | Exceed the published state of the art on tasks from Nature-family papers, in containerised environments | 90 tasks, 6 domains | Paper CC BY 4.0 | 2026-06 (v2 2026-07) | A | https://arxiv.org/abs/2606.24530 |
| FrontierChallenge | Complete end-to-end scientific workflows from fixed inputs | 300 workflows, 97 released | Paper CC BY 4.0 | 2026-08 (v2 2026-09) | A + process score | https://arxiv.org/abs/2608.24979 |
| TruthInsightBench | Open-ended discovery from frozen data, with source conclusions withheld | 40 tasks from 40 studies | Not stated on the page | 2026-09 | A, with artifact-grounded judge items | https://arxiv.org/abs/2609.05079 |
| AgentActionBench (NLPCC 2026 Shared Task 11) | Reproduce ML and AI4Science papers; an MCP-based recorder captures the agent's actions, and traces are scored against rubrics | 150 papers | Paper CC BY-NC-SA 4.0 | 2026-09 | P | https://arxiv.org/abs/2609.11117 |
| Autonomous Science Bench | Closed-loop experimental campaigns against a lab service, scored by discovery and learning gates | 6 campaigns (v0.1) | Paper CC BY 4.0 | 2026-10 (v2 2026-11) | A | https://arxiv.org/abs/2610.18449 |
| PaperBenchX | Reproduce a key experiment and deliver a runnable workflow; every submission is replayed from scratch and only regenerated evidence is scored | 93 tasks, 12 research areas | Paper CC BY 4.0 | 2026-10 | R + P | https://arxiv.org/abs/2610.39744 |
| Science Prediction Universe | Rank candidate experimental conditions by measured outcome | 100 public + 16 private tasks | Paper CC BY 4.0 | 2026-11 | A | https://arxiv.org/abs/2611.15049 |

Notes from the sources:
- **FrontierChallenge:** 75.5 % of non-passing Claude Code trajectories still ended with claims of
  completion (https://arxiv.org/abs/2608.24979).
- **PRBench:** among the failure modes it reports is "fabricating output data"
  (https://arxiv.org/abs/2603.27646).
- **None of the benchmarks above measures provenance capture itself.** No benchmark scores whether an
  analysis's input → program → output record is complete, or whether a manuscript claim traces back to
  the computation that produced it. AgentActionBench records process traces but scores reproduction
  against rubrics.

## 2. Peer-review and error-detection benchmarks

| Benchmark | What it measures | Size | Access | First released | Source |
|---|---|---|---|---|---|
| Benchmarking Agentic Review Systems | Quality tracking (pairwise accuracy on ICLR/NeurIPS 2021–22 papers); recall of injected errors in arXiv papers | 240 papers (quality); 74 papers (errors) | Pipeline in OpenAIReview (MIT); authors "intend to release" the injected edits | 2026-06 | https://arxiv.org/abs/2606.19749 |
| SPOT | Detection of author-acknowledged errors in published papers | 83 papers, 91 errors, 10 fields | Metadata on Hugging Face (amphora/SPOT-MetaData) | 2025-05 | https://arxiv.org/abs/2505.11855 |
| FLAWS | Identification of inserted errors | 713 paper–error pairs | arXiv | 2025-11 | https://arxiv.org/html/2511.21843v1 |
| SPECS (AAAI-26 AI review pilot) | Detection of perturbations across five review criteria | 120 papers, 783 perturbations | Release not stated | 2026-04 | https://arxiv.org/abs/2604.13940 |
| PRISM | Depth, novelty assessment, flaw identification and prioritisation, constructiveness | 600 papers | No data link found | 2026-05 | https://arxiv.org/abs/2605.26730 |
| ReviewArena | Score calibration and accept/reject discrimination | 51,529 papers, 196,099 reviews; evaluation split of 1,002 | Licence not stated | 2026 (ICML workshop) | https://icml.cc/virtual/2026/73438 |
| ReviewBench | Comments mapped to major claims; "consequential" rate, justification, actionability | 145,021 comments, 3 venues | Code MIT; read-only database | 2026-04 | https://reviewer3.com/evidence/reviewbench |
| DeepReview-Bench | Rating prediction, ranking, LLM-judged review text | 1.2k samples | Hugging Face (WestlakeNLP) | 2025-03 | https://arxiv.org/abs/2503.08569 |
| ReviewCritique | Expert sentence-level deficiency labels on human and LLM reviews | NLP papers | GitHub (jiangshdd/ReviewCritique) | 2024-06 | https://arxiv.org/abs/2406.16253 |
| SNOR | Links OpenReview submissions to citations, decisions and review scores | ICLR and NeurIPS | Zenodo, CC BY 4.0 (doi:10.5281/zenodo.15866613) | 2025 | https://arxiv.org/abs/2606.19749 (Appendix F.1) |

Related: [`benchmark_datasets/`](benchmark_datasets/README.md) for the cohorts used in development;
[`related-venues.md`](related-venues.md) for AI-native publishing venues.
