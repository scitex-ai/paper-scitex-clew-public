# ADR-0012: Qwen3.6-35B-A3B serving config for cohort A (TP=2 / 256K / FP8 / FP8-KV)

- **Status**: **Accepted** (2026-06-06)
- **Related PRs**: #77 (ProviderSpec wiring for Qwen36/LiteLLM, `--engine`),
  #85 (cross-node ssh -L tunnel for LiteLLM, Spartan cohort-A array)
- **Related ADRs**: ADR-0007 (Superseded — bare-apptainer runner; replaced
  by SAC-from-SAC + LiteLLM topology this ADR documents),
  ADR-0011 (Claude model default — pending re-status; this ADR covers
  the *local* Qwen serving substrate, not the hosted-Claude path)
- **Supersedes**: the `SPARTAN_QWEN_LITELLM_RECIPE.md` (gitignored,
  2026-06-05) rule "TP=1 is the only correct config; TP=2 wedges on
  shm-broadcast on these nodes" — that rule was vllm-version-bound and
  has been refuted on `vllm+cu129` with `VLLM_WORKER_MULTIPROC_METHOD=spawn`
  (see Notes/Findings #1 below and `FAILED_PATTERNS.md` #16).

## Context

Cohort A is the **structurally-masked reproducibility study** over the
49 Python CORE-Bench capsules (see `GITIGNORED/COHORT_A.md`). The
measurement we want is **scitex-arm vs plain-arm** task-answer accuracy
under the CORE-Bench `evaluations.py` rules (H4). For that comparison
to be sound, both arms must run against the *same* model, served the
*same* way, end-to-end on our own hardware. A hosted-Claude path is
inappropriate for the cohort-A measurement because:

- We do not control the upstream model version or routing during a
  multi-day array run.
- Per-cohort token spend at 49 capsules × N skill tool-calls is
  substantial.
- The scitex arm's skills depend on a large in-prompt context window
  to remain expressive; a small-context handicap would unfairly
  disadvantage the scitex arm and confound the very comparison the
  paper rests on.

Hardware we currently hold (verified via `squeue --me`, 2026-06-05
post-Spartan-recovery): `jobid 25666081 / spartan-gpgpu171`, **2×H100
80GB**, plus 1×H100 and 1×A100 holders for spare/fallback. The
constraint that drove the serving topology: **cohort-A SAC capsules
use the claude-agent-sdk (Anthropic protocol)**. Our local model
(Qwen3.6-35B-A3B) is served by vLLM, which speaks OpenAI-compat —
hence the **LiteLLM Anthropic shim** sitting between them.

```
SAC capsule (Claude SDK)  →  LiteLLM (Anthropic API)  →  vLLM (OpenAI API)
  ANTHROPIC_BASE_URL              127.0.0.1:4000             127.0.0.1:<vllm-port>
  ANTHROPIC_MODEL=qwen36-35b-a3b
  ANTHROPIC_API_KEY=$CLEW_VLLM_TOKEN
```

The 49-capsule sbatch array runs on CPU nodes (`sapphire-cpu64`)
*separate from* the GPU node hosting vLLM/LiteLLM; the array workers
reach `:4000` via the cross-node `ssh -L` tunnel landed in PR #85.

## Decision

For the cohort-A production measurement run on `jobid 25666081`
(2×H100 80GB, `spartan-gpgpu171`), Qwen3.6-35B-A3B is served by vLLM
with the following parameters:

- `--tensor-parallel-size 2` (TP=2 across both H100s).
- `--max-model-len 262144` (256K context).
- `--quantization fp8` (FP8 weights).
- `--kv-cache-dtype fp8` (FP8 KV cache).
- `--max-num-seqs 1` (single request in flight; cohort-A is sequential
  per capsule, no concurrency benefit).
- `--enable-chunked-prefill` (paged prefill, mandatory at this context
  size to keep activation peak bounded).
- `--gpu-memory-utilization 0.95` (leave a small reserve for cudagraph
  capture + transient activations).
- `--distributed-executor-backend mp` (default; Ray NOT required).
- Environment: `VLLM_WORKER_MULTIPROC_METHOD=spawn` (MANDATORY; see
  Notes/Findings #1).
- Bind: `--host 127.0.0.1` ONLY (Spartan policy: never `0.0.0.0`).

**Auth**: the vLLM API token is passed via the **`VLLM_API_KEY`
environment variable**, NOT via the `--api-key` command-line flag.
This closes the cmdline-leak channel (the token would otherwise appear
in `ps`, in any wrapper-script log, and in shell history). The token
itself is materialized at runtime from
`/run/clew-secrets/vllm-token:ro` (bind-mounted by the agent restart
that provisions `CLEW_VLLM_TOKEN`); the launcher script reads the bind
and exports it as `VLLM_API_KEY` immediately before `vllm serve`.

**LiteLLM shim**: runs on `127.0.0.1:4000` on the same GPU node, with
the Anthropic adapter pinned to `litellm == 1.52.16` (verified by the
cohort-A production smoke 2026-06-05; unpinned `latest` broke the
adapter — see Consequences + FAILED_PATTERNS #18). The 49-task CPU
array workers reach `:4000` via the cross-node `ssh -L 4000:127.0.0.1:4000`
tunnel established by the per-array prologue (PR #85).

## Rationale / Why

The cohort-A measurement is **scitex-vs-plain** accuracy on identical
substrate. Two axes are in tension:

1. **Reasoning quality** — bigger / less-quantized weights give cleaner
   answers per call.
2. **Context room** — the scitex arm's skills/tooling need headroom
   to express the full DAG-aware reasoning the paper claims is the
   advantage; truncated context cripples the scitex arm specifically
   (the plain arm is less context-hungry by construction).

**The operator and lead chose, at the 2026-06-05 gate, to prioritize
context room over BF16 cleanness.** Reasoning: a small-context
handicap would systematically disadvantage the scitex arm and
contaminate the measurement we actually care about, in a way that an
FP8-quant confound (symmetric across both arms) does not. The FP8
confound is documented (see Consequences) and is the subject of a
separate context-length sweep study.

**Why not 1M context (the original ask)?** Physically infeasible at
the FP8/FP8 ceiling on 2×H100 80GB. KV math:

> Qwen3.6-35B-A3B: 64 layers, GQA with 8 KV heads, head_dim 128. KV
> per token in FP8 = `8 heads × 128 head_dim × 2 (K+V) × 1 byte × 64
> layers` ≈ **131 KB**. At 1M tokens: ~**131 GiB of KV**. 2×H100 =
> 160 GiB total VRAM. FP8 weights ≈ 33 GiB total (~16.5 GiB/GPU at
> TP=2). After weights + cudagraph capture + activation overhead,
> steady free per GPU is ~3.5 GiB → ~**7 GiB total free for KV**.
> Shortfall vs 1M-KV need: **~124 GiB**.

256K (`262144`) is the measured ceiling at FP8 weights / FP8 KV /
`--max-num-seqs 1` / chunked prefill on this hw+model combo (steady
77.5 / 81.5 GiB used per GPU; see `FAILED_PATTERNS.md` #17). Going to
512K would require **TP=4 (4×H100)**, which we do not currently hold
post-recovery — the 4×H100 stretch holder (`25666085`) was not in
post-recovery `squeue`.

Cohort-A solver prompts are well under 30K tokens; 256K is therefore
ample for the production run and not a binding constraint on the
measurement.

## Consequences

**FP8 weights + FP8 KV introduces a reasoning-quality confound vs
BF16.** This is a **documented limitation of the cohort-A measurement
run** and is acknowledged in the eventual paper-side caveat. The
confound applies symmetrically to both arms (scitex and plain see the
same quantized weights), so it does not bias the *direction* of the
H4 comparison, but it does set a quality floor that a future BF16
re-run could exceed. Mitigation: a separate **context-length /
quantization sweep study** is planned (cross-link TODO — experiment
plan PR not yet open; mark and link from this ADR when it lands).

**Operational consequences:**

- The 49-task sbatch array runs on CPU nodes that are *not* the GPU
  node; each task must reach `:4000` on the GPU node via the cross-node
  `ssh -L` tunnel landed in PR #85. The per-array prologue establishes
  the tunnel; without it, every array task fails at first Anthropic
  request.
- Token transport via `VLLM_API_KEY` env (NOT `--api-key`) closes the
  cmdline-leak channel. The launcher must read
  `/run/clew-secrets/vllm-token:ro` and `export VLLM_API_KEY` *before*
  invoking `vllm serve`; the token must never appear on a command line
  or in a committed config.
- vLLM and LiteLLM logs are created with `chmod 600` from the start
  (NOT chmod'd post-hoc), closing the log-leak channel — the token
  appears in LiteLLM's startup banner when set via env, and a
  world-readable log would leak it.
- **LiteLLM version is pinned** to `litellm == 1.52.16` (verified by
  the cohort-A production smoke 2026-06-05). Unpinned `latest` from
  the cu129 venv rebuild broke `/v1/messages` for `openai/` upstreams
  with `anthropic_messages() missing 2 required positional arguments`
  (HTTP 500); pinning to `1.52.16` recovered the Anthropic shape.
  See FAILED_PATTERNS #18 for the regression details and escalation
  playbook (1.52.16 → 1.48.18 → 1.45.4 if a future regression occurs).
  Treat the pin as load-bearing — do not bump LiteLLM mid-array.

## Notes / Findings

**1. TP=2 is NOT wedged on vllm+cu129 with `VLLM_WORKER_MULTIPROC_METHOD
=spawn`.** This supersedes the prior recipe rule "TP=2 forbidden on
these nodes" (which was vllm-version-bound and has since been fixed
upstream). The prior wedge was a fork-vs-CUDA deadlock in the
multiprocessing-fork worker startup, fatal on the 2×H100 node topology
when CUDA contexts were inherited via `fork`. Subsequent vLLM releases
made `spawn` either the default or a safe-and-supported alternative.
The mandatory pre-launch env is `VLLM_WORKER_MULTIPROC_METHOD=spawn`;
without it, the legacy deadlock can still occur on some builds. The
benign-but-noisy shm-broadcast warning lines still appear in logs
during `torch.compile` busy windows and clear without progress halt.
**Escalation order** if TP=2 wedges in a future bring-up:
`NCCL_SHM_DISABLE=1 NCCL_P2P_DISABLE=1` → `--distributed-executor-backend
ray` → report exact wedge point with `vllm.log` tail. Do NOT fake
success. (Mitigation playbook: `GITIGNORED/FAILED_PATTERNS.md` #16.)

**2. 1M context is infeasible on 2×H100 80GB even at FP8 weights +
FP8 KV.** First attempt at `--max-model-len 1048576 --quantization fp8
--kv-cache-dtype fp8 --max-num-seqs 1 --enable-chunked-prefill
--gpu-memory-utilization 0.95` → `torch.OutOfMemoryError` during KV
cache allocation. Fallback to `--max-model-len 262144` (256K) with all
other flags unchanged → SERVES cleanly. KV math (reproduced from the
Rationale section above for findings-block self-containment):

| Quantity                                | Value           |
|-----------------------------------------|-----------------|
| Layers                                  | 64              |
| KV heads (GQA)                          | 8               |
| Head dim                                | 128             |
| Bytes per FP8 element                   | 1               |
| KV per token (FP8)                      | ≈ 131 KB        |
| KV need at 1M tokens                    | ≈ 131 GiB       |
| Total VRAM (2×H100)                     | 160 GiB         |
| FP8 weights (total)                     | ≈ 33 GiB        |
| Steady free for KV (per GPU, post-weights+overhead+cudagraph) | ≈ 3.5 GiB |
| Steady free for KV (total)              | ≈ 7 GiB         |
| Shortfall vs 1M-KV need                 | ≈ 124 GiB       |

**256K is the practical ceiling.** 512K would need TP=4 (4×H100),
which we do not currently hold. Per-config context-ceiling table for
Qwen3.6-35B-A3B on this hw (full version with INT4 / BF16 rows in
`GITIGNORED/FAILED_PATTERNS.md` #17):

| TP | Weights | KV    | Ceiling   |
|----|---------|-------|-----------|
| 1  | BF16    | BF16  | ~65K      |
| 2  | BF16    | BF16  | ~130K     |
| 2  | FP8     | FP8   | **256K**  |
| 2  | FP8     | INT4  | ~512K (UNTESTED on A3B MoE+Mamba) |
| 2  | INT4    | INT4  | ~1M (UNTESTED; heavy quant)       |

For any *future* cohort measurement run, prefer the config minimizing
quant confound subject to context budget. BF16 is strictly preferred
if the cohort's context budget fits; FP8 acceptable only with
operator-acknowledged paper-side caveat (the cohort-A case here).

**3. INT4-KV pursuit was REJECTED** at the 2026-06-05 gate. Reasons:
untested for Qwen3.6 A3B's MoE+Mamba layers, and further
quantization *compounds* the scitex-vs-plain measurement confound that
is the paper's core comparison.
