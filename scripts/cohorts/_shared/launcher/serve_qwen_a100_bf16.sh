#!/bin/bash
# scripts/cohorts/_shared/launcher/serve_qwen_a100_bf16.sh
#
# Bring up the Qwen serving stack (vLLM + LiteLLM Anthropic shim) on an
# A100 node for the cohort pilot.
#
# Why BF16 (not the H100 run's FP8): A100 (Ampere) has no native FP8 tensor
# cores, so FP8 weights emulate slowly/unreliably there. BF16 is also the
# cleaner choice for the scitex-vs-plain measurement (no quantization
# confound). 35B BF16 across 2x A100-80GB (tensor-parallel-size 2) leaves
# ample KV room at 128k context.
#
# Faithfully adapted from the proven H100 launcher (clew_engine_only.sh):
# only the model (FP8 -> BF16), tensor-parallel size (1 -> 2), and the shim
# bind host (0.0.0.0 -> 127.0.0.1, per Spartan never-0.0.0.0 policy) change.
#
# Run ON the GPU node inside its step_extern cgroup so it survives ssh
# disconnect (durable-vLLM pattern, docs/COHORT_RUNTIME_STACK.md):
#   ssh -o "ProxyCommand=ssh -W %h:%p spartan-login1" <gpu-node>
#   nohup bash <repo>/scripts/cohorts/_shared/launcher/serve_qwen_a100_bf16.sh \
#       >/dev/null 2>&1 </dev/null & disown
set -uo pipefail

# CUDA toolkit: vLLM JIT-compiles kernels and needs nvcc. Load the module;
# pin the shared easybuild path as a belt if the module hierarchy hides it.
module load CUDA/12.8.0 2>/dev/null || module load CUDA 2>/dev/null || true
if ! command -v nvcc >/dev/null 2>&1; then
    PINNED_CUDA=/apps/easybuild-2022/easybuild/software/Core/CUDA/12.8.0
    if [ -x "$PINNED_CUDA/bin/nvcc" ]; then
        export CUDA_HOME="$PINNED_CUDA"
        export PATH="$PINNED_CUDA/bin:$PATH"
        export LD_LIBRARY_PATH="$PINNED_CUDA/lib64:${LD_LIBRARY_PATH:-}"
    fi
fi
echo "[serve] nvcc=$(command -v nvcc || echo NONE)"

SCR=/data/scratch/projects/punim0264/$USER
# shellcheck source=/dev/null
source "$SCR/vllm-venv/bin/activate"
MODEL="$SCR/hf/Qwen3.6-35B-A3B" # BF16 weights (A100 has no native FP8)
export UV_CACHE_DIR="$SCR/.uv-cache" XDG_CACHE_HOME="$SCR/.xdg-cache"
# Model native max is 65536; YaRN rope-scaling x2 -> 131072 usable context.
export VLLM_ALLOW_LONG_MAX_MODEL_LEN=1

VLLM_LOG="$SCR/clew_vllm_bf16.log"
echo "[serve] $(date -u +%FT%TZ) node=$(hostname) starting vLLM (BF16, TP=2, 128k) ..."
vllm serve "$MODEL" --served-model-name qwen36-35b-a3b \
    --tensor-parallel-size 2 --gpu-memory-utilization 0.92 \
    --max-model-len 131072 --max-num-seqs 8 \
    --hf-overrides '{"rope_scaling":{"rope_type":"yarn","factor":2.0,"original_max_position_embeddings":65536}}' \
    --enable-auto-tool-choice --tool-call-parser qwen3_xml --reasoning-parser qwen3 \
    --host 127.0.0.1 --port 8765 >"$VLLM_LOG" 2>&1 &
VLLM_PID=$!

ok=0
for _ in $(seq 1 300); do
    curl -sf http://127.0.0.1:8765/v1/models >/dev/null 2>&1 && {
        ok=1
        break
    }
    kill -0 "$VLLM_PID" 2>/dev/null || {
        echo "[serve] FATAL: vLLM died early; tail:"
        tail -40 "$VLLM_LOG"
        exit 1
    }
    sleep 5
done
[ "$ok" = 1 ] || {
    echo "[serve] FATAL: vLLM never came up in ~25 min"
    kill "$VLLM_PID" 2>/dev/null
    exit 1
}
echo "[serve] vLLM up on 127.0.0.1:8765"

# LiteLLM Anthropic shim (claude-agent-sdk speaks Anthropic; vLLM speaks
# OpenAI). Bind 127.0.0.1 only; cross-node consumers reach it via ssh -L.
litellm --config "$SCR/litellm_qwen.yaml" --host 127.0.0.1 --port 4000 >"$SCR/clew_litellm_bf16.log" 2>&1 &
for _ in $(seq 1 90); do
    curl -sf http://127.0.0.1:4000/health/liveliness >/dev/null 2>&1 && break
    sleep 2
done
echo "[serve] === READY: vLLM 127.0.0.1:8765 + LiteLLM 127.0.0.1:4000 on $(hostname) — holding ==="
wait
# EOF
