# v2 experiment STATUS
updated 2026-05-31T16:45:44+00:00

seed: **20260531**  step2_prefix: 5

## Step 1 (Qwen, 20 Q/cohort)
| cohort | arm | done | running | pending | n_claims_sum |
|---|---|---|---|---|---|
| A | scitex | 14/20 | 6 | 0 | 84 |
| A | plain | 17/20 | 3 | 0 | 93 |
| B | scitex | 9/20 | 11 | 0 | 41 |
| B | plain | 11/20 | 9 | 0 | 48 |
| C | scitex | 5/20 | 15 | 0 | 5 |
| C | plain | 0/20 | 7 | 13 | 0 |

## Step 2 (Anthropic — Haiku & Opus, 5 Q/cohort)
| cohort | model | arm | done | pending |
|---|---|---|---|---|
| A | claude-haiku-4-5 | scitex | 0/5 | 5 |
| A | claude-haiku-4-5 | plain | 0/5 | 5 |
| A | claude-opus-4-8[1m] | scitex | 0/5 | 5 |
| A | claude-opus-4-8[1m] | plain | 0/5 | 5 |
| B | claude-haiku-4-5 | scitex | 0/5 | 5 |
| B | claude-haiku-4-5 | plain | 0/5 | 5 |
| B | claude-opus-4-8[1m] | scitex | 0/5 | 5 |
| B | claude-opus-4-8[1m] | plain | 0/5 | 5 |
| C | claude-haiku-4-5 | scitex | 0/5 | 5 |
| C | claude-haiku-4-5 | plain | 0/5 | 5 |
| C | claude-opus-4-8[1m] | scitex | 0/5 | 5 |
| C | claude-opus-4-8[1m] | plain | 0/5 | 5 |

## last paths
- `A|qwen36-35b-a3b|scitex` capsule-0940461: `/data/scratch/projects/punim0264/agent/clew_runs/A/scitex/capsule-0940461`
- `A|qwen36-35b-a3b|plain` capsule-0940461: `/data/scratch/projects/punim0264/agent/clew_runs/A/plain/capsule-0940461`
- `B|qwen36-35b-a3b|scitex` bix-06: `/data/scratch/projects/punim0264/agent/clew_runs/B/scitex/bix-06`
- `B|qwen36-35b-a3b|plain` bix-06: `/data/scratch/projects/punim0264/agent/clew_runs/B/plain/bix-06`
- `C|qwen36-35b-a3b|scitex` hb014: `/data/scratch/projects/punim0264/agent/clew_runs/C/scitex/hb014`
- `C|qwen36-35b-a3b|plain` hb014: `/data/scratch/projects/punim0264/agent/clew_runs/C/plain/hb014`
