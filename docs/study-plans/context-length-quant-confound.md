# Study plan — context-length effect, isolated from the FP8-quant confound

Status: **Proposed** (2026-06-06)
Owner: cohort-A measurement workstream
Related cohort doc: [`GITIGNORED/COHORT_A.md`](../../GITIGNORED/COHORT_A.md) (H4 paired-arm design)
Related serving recipe: [`GITIGNORED/SPARTAN_QWEN_LITELLM_RECIPE.md`](../../GITIGNORED/SPARTAN_QWEN_LITELLM_RECIPE.md)
Related ceiling table: [`GITIGNORED/FAILED_PATTERNS.md` §17](../../GITIGNORED/FAILED_PATTERNS.md)
<!-- TODO: cross-link to the sibling ADR (context-length / FP8 confound) once its PR number lands -->

## 1. Hypothesis (H_ctx)

> **The scitex-arm CORE-Bench accuracy gain over plain-arm increases monotonically with the served context budget up to a saturation point X, holding model and quantization fixed.**

Operationalized:

- Effect of interest: `Δ(C, Q) = acc_scitex(C, Q) − acc_plain(C, Q)` at context cap `C ∈ {32K, 65K, 130K, 256K}` and quant config `Q ∈ {BF16/BF16, FP8/FP8}`.
- Primary prediction: at fixed `Q`, `Δ(C, Q)` is non-decreasing in `C` over the tested range, with the rise concentrated below some saturation cap `X` (we hypothesize `X ≈ 130K` based on the scitex skill payload size; the experiment is what pins it).
- Secondary prediction (confound separator): `Δ(130K, BF16) ≈ Δ(130K, FP8)` — i.e. swapping BF16 for FP8 at the same context cap does not materially erode the scitex advantage.

## 2. Background

The cohort-A H4 design (`COHORT_A.md`) compares two paired arms on the 49 Python CORE-Bench capsules: **agent-A (plain)** vs **agent-B (scitex)**. The arm difference is implemented entirely via the in-context prompt payload — see `scripts/cohorts/_shared/prompt.tmpl` (scitex, 93 LOC + workdir-example tree + `CLEW_EVAL_ADAPTER.md` reference + capsule docs it pulls in) vs `scripts/cohorts/_shared/prompt_plain.tmpl` (plain, 69 LOC, no skill scaffold). The scitex arm is an **in-context skill load**: the agent must page in the scaffold, the example tree, and the translation guide, and then still have working-memory room for the capsule's own code/data/REPRODUCING.md.

This makes the scitex arm's measured advantage potentially **context-budget dependent**: if the model is served at a max context too tight to fit `(skill scaffold) + (capsule materials) + (agent working trace)`, the scitex payload either gets truncated or starves the working trace — and the arm difference compresses toward zero for the wrong reason.

The production cohort-A serving config (`SPARTAN_QWEN_LITELLM_RECIPE.md`) is **TP=2, max_model_len=256K, --quantization fp8 --kv-cache-dtype fp8** on 2×H100 80GB. This config was forced by `FAILED_PATTERNS.md §17`: at BF16 weights + BF16 KV the practical ceiling on 2×H100 is ~130K (KV math: ~131 KB/token at FP8 × 8 GQA-heads × 64 layers × 2 GPUs → ~7 GiB KV budget after weights+overhead, so 256K needs FP8 KV); 1M is infeasible (~131 GiB of KV alone). FP8 was therefore the **only** route to a 256K context on the available hardware, and that decision is **confounded with the choice to give the scitex arm more context room**. Per `FAILED_PATTERNS.md §17`'s decision note: *"INT4-KV pursuit REJECTED — further quant COMPOUNDS the scitex-vs-plain measurement confound that's the paper's core comparison."* The same caveat applies in the other direction here — the FP8 step we already took needs to be auditable.

If the headline number from cohort-A production (TP=2 / FP8 / 256K) shows scitex beating plain, the paper must be able to answer: *is that because scitex needed the extra context room (validates the design intent), or because FP8 disproportionately degraded the plain arm's pattern-matching (confound that makes the scitex claim weaker)?* This study exists to answer that question.

## 3. Design — three orthogonal axes

| Axis | Levels |
|------|--------|
| **CONTEXT** | 32K, 65K, 130K, 256K (as `vllm serve --max-model-len`) |
| **QUANT** | BF16/BF16 (BF16 weights, BF16 KV) ; FP8/FP8 (FP8 weights, FP8 KV) |
| **ARM** | scitex (`prompt.tmpl`), plain (`prompt_plain.tmpl`) |

### Cell coverage

Full 4×2×2 = 16 cells is **not all feasible** on 2×H100 80GB. Per `FAILED_PATTERNS.md §17` the BF16/BF16 ceiling is ~130K; the 256K BF16 cell is infeasible without escalating to 4×H100 (which is out of scope — and `25666085` is no longer in post-recovery squeue, per the recipe).

Feasible cells (**14 unique server configs × arm**):

| Context | BF16/BF16 | FP8/FP8 |
|---------|-----------|---------|
| 32K     | scitex + plain | scitex + plain |
| 65K     | scitex + plain | scitex + plain |
| 130K    | scitex + plain  ← **KEY confound separator** | scitex + plain  ← **KEY confound separator** |
| 256K    | *infeasible* (KV OOM) | scitex + plain |

That gives 4 BF16 server configs (32K, 65K, 130K — 3 contexts) plus 4 FP8 server configs (32K, 65K, 130K, 256K) = **7 unique vLLM bring-ups**, each measured against both arms over the 49 capsules.

> Note: a server brought up at `--max-model-len 256K` can in principle answer 32K and 65K requests too, but mixing context caps across cells defeats the design — the scitex arm's prompt must be evaluated under the exact KV budget the model was advertised with, because vLLM's KV allocator behavior at the cap is part of what we are measuring. Each cell uses a server brought up at its own cap.

## 4. Confound controls

1. **The 130K BF16-vs-FP8 cell pair is the load-bearing comparator.** Both server configs are feasible; both run the same 49 capsules × 2 arms. Outcomes:
   - If `acc_scitex(130K, BF16) ≈ acc_scitex(130K, FP8)` AND `acc_plain(130K, BF16) ≈ acc_plain(130K, FP8)` → FP8 is approximately quality-neutral at 130K for this workload, and the cohort-A FP8/256K headline is attributable to context, not quant. ADR-0009 caveat can stay light-touch.
   - If FP8 systematically lowers scitex (or plain) accuracy at 130K → the quant confound is real. The paper's primary cohort-A number then either (a) moves to BF16/130K with an explicit "narrower context, cleaner signal" framing, or (b) keeps FP8/256K but adds a measured-confound caveat to Methods. Decision rule in §9.
2. **Same 49 capsules, same difficulty tier, same oracle, same SLURM array template across all cells** — only the vLLM serve config and the arm-prompt change. This holds the rest of the pipeline (launcher, SAC capsule, LiteLLM shim, verifier, oracle) constant.
3. **Paired by capsule.** The primary effect is the per-capsule paired difference `scitex − plain`, then aggregated across the 49 capsules. This absorbs capsule-level difficulty variance (some capsules are intrinsically easier than others) into the within-pair difference.
4. **Single vLLM bring-up per (context, quant) server config**, both arms share it. This removes any per-arm KV-cache-allocator drift; the server is stateless across requests (vLLM clears KV between requests on this workload).
5. **Sampling and decoding held fixed across cells**: `temperature=0`, same `max_tokens` cap (large enough not to be reached at any context), same seed (when honored). Recorded in the per-cell manifest.
6. **Order of cells randomized** (or at minimum, BF16/FP8 cells at the same context interleaved) so wall-clock drift on the Spartan node does not alias onto the quant axis.
7. **Capsule-level exclusion rule, pre-registered**: if a capsule fails for an infrastructure reason (oracle null, capsule timeout > 30 min, extraction error) in ≥3 of the 14 cells, it is dropped from the headline mean **for all cells** (paired discipline). The per-cell raw counts are still reported.

## 5. Metrics

**Primary**: per-capsule accuracy under CORE-Bench `evaluations.py` rules (`data/cohort_a_corebench/src/benchmark/evaluations.py`):

- Numeric answers: pass iff inside the 95 % prediction interval `mean ± t × σ × √(1+1/n)` over the 3 reference runs.
- String answers: case-insensitive equality.
- List answers: exact equality.
- Vision keys (`*fig*`): excluded from this study (separate judge pipeline; would add a second confound).

**Per-cell report**: mean ± 95% CI over the 49 capsules (Wilson interval for the binomial pass-rate). **Primary effect: `Δ(C, Q) = acc_scitex(C, Q) − acc_plain(C, Q)`** with a paired-bootstrap 95% CI.

**Secondary**:

- Latency per capsule (median + p90).
- Total prompt+completion tokens per capsule.
- Failure-mode distribution: `{ extraction_error, oracle_null, capsule_timeout, model_refusal, other }`.
- Per-capsule trace length (decision-step count, when available from the SAC capsule manifest).

**Per-(context, quant) summary table** (one row per server config, two columns per arm + delta):

```
context | quant | acc_scitex | acc_plain | Δ (paired) | 95% CI | latency_p50 | tokens_p50
```

## 6. Sample size

49 paired observations per cell (the 49 Python cohort-A capsules) is adequate for detecting a medium paired effect (Cohen's `dz ≈ 0.4`) at `α = 0.05`, power ≈ 0.80 — a paired `t` requires roughly `n ≈ (z_{1−α/2} + z_{1−β})² / dz² ≈ (1.96 + 0.84)² / 0.16 ≈ 49`. This is exactly the cohort-A capsule count, which is a coincidence we'll take but not lean on; if pilot data from the 130K cells shows a smaller observed `dz` (≲ 0.3), escalate to either (a) re-running each cell with a different random sampling seed for non-deterministic decoding, paired by `(capsule, seed)`, or (b) shrinking the design to fewer cells (drop 32K, keep 65K/130K/256K) to free budget for replication.

## 7. Compute budget

Per-cell cost: 49 capsules × ~5 min/capsule median (cohort-A pilot estimate) = ~4 GPU-hours per arm, ~8 GPU-hours per (context, quant) cell on 2×H100.

7 server configs × 8 GPU-hours/cell ≈ **56 GPU-hours total** on 2×H100. Add ~10% for vLLM bring-up + warm-up (KV cache warm, first-request compile) → **~62 GPU-hours headline budget**.

Bring-up amortization: each (context, quant) server config requires one bring-up. BF16 cells share a binary build path; FP8 cells share one; switching between them is a vLLM relaunch with different `--quantization` flag, not a different vLLM build. Per-cell bring-up dominated by safetensors load (~2–3 min) + torch.compile warm (~3–5 min) per `FAILED_PATTERNS.md §16/§17`.

Hardware: jobid `25666081` (gpu-h100-2x, spartan-gpgpu171) per the recipe is the right home for TP=2. The TP=1 holder `25666086` cannot fit the BF16 cells above 65K and cannot fit FP8 cells above ~130K — TP=2 is required for the 130K+ contexts; see `FAILED_PATTERNS.md §17` ceiling table.

## 8. Schedule / sequencing

Dependencies:

- D1: Cohort-A production run (TP=2 / FP8 / 256K, both arms) — already approved, in flight per `SPARTAN_QWEN_LITELLM_RECIPE.md`. **This is the headline number; this study explains/qualifies it, not gates it.**
- D2: TP=2 BF16/130K paired arm — no infra change beyond a vLLM relaunch with `--quantization` removed and `--max-model-len 131072`. Highest-priority follow-up to D1 because it lands the **130K BF16-vs-FP8 confound separator** (§4 control 1).
- D3: Remaining cells as a queued sweep — 32K and 65K both quants (low context, fast bring-up, cheap) → 130K FP8 (pairs with D2) → smoke any one capsule per cell first to catch config errors before launching the full 49.
- D4: Aggregation + analysis — one `register_claims.py` block per cell, plus a combined sweep table in the manuscript supplement.

Operator hold-time dependencies: each BF16↔FP8 transition needs a fresh vLLM bring-up on the held H100 holder. Operator decision needed if the 4×H100 holder (`25666085`) returns post-maintenance — would unblock a BF16/256K cell that closes out the matrix (currently the only infeasible cell).

## 9. Decision rules at study end

| Outcome | Interpretation | Paper-side action |
|---------|----------------|-------------------|
| **H_ctx confirmed AND FP8 ≈ harmless at 130K** | Scitex needs context room (validated); FP8 is quality-neutral on this workload at this context. The 256K/FP8 production result is the right primary. | Keep cohort-A FP8/256K as the headline. Document the 130K BF16-vs-FP8 cross-check in Methods as the confound-control receipt. ADR-0009 caveat retained as-is. |
| **H_ctx confirmed BUT FP8 degrades scitex disproportionately at 130K** | The 256K result is contaminated: some of the apparent scitex advantage at 256K is actually plain being hurt more by FP8, not scitex being helped more by context. | Move headline to BF16/130K (cleaner signal, smaller context). Report 256K/FP8 as a sensitivity / capacity-ceiling result with the measured quant penalty disclosed. Open a new ADR documenting the headline-config change. |
| **H_ctx confirmed AND FP8 degrades both arms symmetrically** | Quant lowers absolute accuracy but not the arm difference. Scitex advantage is real and context-dependent. | Headline can stay at 256K/FP8 if absolute number is acceptable, OR move to BF16/130K if reviewers will prefer cleaner absolute numbers. Note the symmetric penalty in Methods. |
| **H_ctx rejected (no monotonic Δ increase with context)** | The scitex skill scaffold does not require headroom beyond what a small (≤65K) context already provides — it's a prompt-quality effect, not a context-budget effect. | Use BF16/65K throughout future cohorts (zero quant confound, TP=1 holder, much cheaper). Revise the cohort-A serving-config rationale; the 256K push was unnecessary. Open an ADR retiring the 256K requirement. |
| **Mixed / non-monotonic Δ across context** | E.g. Δ rises 32K→65K then plateaus and slightly dips at 256K. | Report saturation point X explicitly. Recommend the smallest context above X as the serving config for future cohorts. Note any dip as a candidate for follow-up (over-long prompts may degrade reasoning models). |

## 10. Out of scope

- Tensor-parallel size sweep (TP=1 vs TP=2 vs TP=4): the 4×H100 holder is unavailable post-recovery and TP=1 cannot serve the headline contexts. TP is held at 2 for all cells.
- INT4 KV / INT4 weight cells: rejected per `FAILED_PATTERNS.md §17` decision — adds a second quant confound on a quant axis we already control with FP8/BF16.
- Model swap (a different reasoning model at the same contexts): would shift the in-context-skill-load story entirely. Separate study.
- Cohort B / cohort C: this study is scoped to cohort-A capsules to keep oracle/scoring constant. Generalization is a downstream question.

## 11. Provenance

- Lead brief: msg `6d664f2f` (2026-06-06) — design the study; the BF16-vs-FP8-at-130K cell is explicitly named as the confound separator.
- Cohort-A H4 paired design: `GITIGNORED/COHORT_A.md` (2026-05-04, ywatanabe).
- Cohort-A serving recipe and FP8 decision: `GITIGNORED/SPARTAN_QWEN_LITELLM_RECIPE.md` (2026-06-05).
- Per-config context ceiling table and the FP8-quant-confound caveat: `GITIGNORED/FAILED_PATTERNS.md` §16 (TP=2 spawn), §17 (1M infeasibility + 256K ceiling + INT4 rejection).
- Arm prompts: `scripts/cohorts/_shared/prompt.tmpl` (scitex, 93 LOC), `scripts/cohorts/_shared/prompt_plain.tmpl` (plain, 69 LOC).
- Scoring rules: `data/cohort_a_corebench/src/benchmark/evaluations.py` (CORE-Bench upstream).

<!-- EOF -->
