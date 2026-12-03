# Hypotheses and contribution — paper-scitex-clew

Status: DRAFT for researcher agreement (updated 2026-11-17; E2/E5 rows updated 2026-11-25 with the
provisional decisions of 2026-11-19; E2 size metric `DECIDED` by the researcher 2026-11-28).
Nothing here is a verified result.
Thresholds marked `PROPOSED` become pre-registered only when frozen at date T (see
[`study-plans/e2-e5-and-evaluation-protocol.md`](study-plans/e2-e5-and-evaluation-protocol.md)).
Project direction and working rules: [`../AGENTS.md`](../AGENTS.md).

## Headline

Generation is now cheap; verification is the bottleneck. SciTeX records **input → executable →
output triplets unconsciously**, as a side effect of tools researchers already use, and **Clew traces
a manuscript claim back to a minimal DAG** instead of piles of logs — for AI agents and human
researchers alike.

Guiding principle: the forward path from question to result (A → B) may be uncertain, e.g.
AI-driven exploration, provided the backward path from result to source (B → A) is verified
deterministically.

Boundary: Clew establishes **provenance** (this result came from this code and data, unchanged),
not **correctness** (the result is scientifically right).

## Contribution

| ID | Contribution | Evidence |
|---|---|---|
| C1 | **Clew**: hash-linked DAG (Source → Input → Processing → Output → Claim); edges bound by content hash; claim → source back-resolution; slices at three levels (run closure, path-pruned, declared inputs); claim value-vs-source check | E1–E3, E5; tests in scitex-clew |
| C2 | **Unconscious capture in real tools**: `@stx.session`, `stx.io`, figrecipe, stats, scholar, writer record into Clew without author effort; lint rules (owned by each package, dispatched by scitex-dev) and agent hooks keep code in that form | E1; manipulation checks |
| C3 | **Use by agents and humans**: newcomer agents onboarded by a general project rule + preloaded skills; humans read the minimal DAG | E4; agent arms A0–A3 |

## Primary experiments

| ID | Question | Measure | Status |
|---|---|---|---|
| E1 | Are triplets captured without extra effort? | recall / precision of Clew records vs an independent syscall trace, scored per script/session | instrument merged (`scripts/_capture_recall`); toy: recall 6/9, precision 1.0; first real agent run (A3 toy): script-level 3/4, precision 1.0 — the miss (config file) is fixed in scitex-session 0.3.4 |
| E2 | Is the claim back-trace a minimal, sufficient DAG? | sufficiency by slice-only re-run; minimality by node ablation; size = slice reviewer files vs the reviewer view, a file count, per-claim median at L1 with a 95 % bootstrap CI, descriptive, no threshold; bytes and the other views alongside (`DECIDED`, researcher 2026-11-28: "File count, no threshold"; study plan §2.1) | development (not results), batch-2 replay on clew 0.30.0: L1 sufficiency 51/51, minimality 256/270 = 0.95 ([dev run](dev-runs/2026-11-19-rebuild-clew030.md)); slice/reviewer-view files 0.167 ([dev run](dev-runs/2026-11-19-rebuild-clew031.md)), CI not yet computed. Original "≤ 10 % of raw bytes" target missed (median 0.395 on clew 0.26.0, 0.385 on 0.30.0; data files dominate); the file-count metric was defined after that miss was seen (study plan §2.2) |
| E3 | Is the trace faithful under faults? | detection / localisation / false alarms for planted faults | verified on toy: upstream tamper → STALE_LINEAGE; source edit → HASH_MISMATCH; wrong claimed value → VALUE_MISMATCH |
| E4 | Is the minimal DAG readable? | fault-finding time / accuracy, slice vs raw logs (humans, agents) | design only; human study may need ethics approval |
| E5 | Is it cheap? | recording cost as a fixed per-run cost + a per-input cost, not % overhead (`PROPOSED`, provisional 2026-11-19; study plan §4); verification cost ∝ slice size | development (not results), clew 0.31.0: Δ 0.73–0.78 s per session, ≈ 1.9 ms (small) / 3.6 ms (1 MiB) per input ([dev run](dev-runs/2026-11-19-rebuild-clew031.md)); original "≤ 10 % wall" target missed on short sessions |

Capsule answer accuracy (agent arms A0 plain … A3 full SciTeX) is reported only as a no-harm check.

## Findings that shape the design (development, not results)

- Passive skills alone did not change a newcomer agent's behaviour; a short general project rule
  (AGENTS.md) plus preloaded skills did → every arm comparison needs a **manipulation check** and an
  **environment assertion** (the agent's tool shell may not use the interpreter you think).
- Run-level capture cannot know which input produced which output; per-output minimality needs
  declared inputs (`derived_from`) from tools that know them — the paper must state this boundary.
- Recording is automatic, slicing is not: the minimal DAG is produced on demand by `clew slice`
  (the E2 instrument calls `clew slice --json`), not when a claim is registered or verified → the
  paper must say so (researcher note, 2026-11-19).
- Exact version pins in the umbrella package silently downgraded components → libraries declare
  `>=` floors; exact versions live only in experiment lock files.

## Mapping to earlier numbering

| Here | Company decks (Oct 2026) | Card protocol (2026-10-03) | Manuscript (pre-2026-11) |
|---|---|---|---|
| E4 (readability, minimal DAG) | 仮説3 (shortest path helps review) | — | implied ("human-navigable") |
| C2 + agent arms (translation into SciTeX form) | 仮説2 (linter + AI translation) | H1 | "Translating Published Capsules" |
| A2 vs A3 (graph feedback) | 仮説1 (graph feedback helps agents) | H2 (held) | not tested; old cohort-A tie compared scitex vs plain |

The manuscript's discussion H1/H2 (task difficulty; provenance as discipline) are post-hoc
explanations of the June cohort-A tie, not hypotheses of this paper.

## Decisions needed from the researchers

1. Accept or revise the headline and C1–C3.
2. Set the `PROPOSED` thresholds (study plan, #227) and the freeze date T.
3. Decide whether E4's human arm enters this paper (ethics approval).
4. Decide which results the first submission must contain.
5. Confirm or revise the provisional E5 cost form of 2026-11-19 (study plan §4). The E2 size metric
   was decided on 2026-11-28 ("File count, no threshold"; study plan §2.1). The open instrument items
   of both are listed in the study plan.
