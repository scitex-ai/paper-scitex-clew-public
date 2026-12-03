# workdir-example — the SciTeX idiom in ~90 lines

A minimal but **real, runnable** SciTeX research project. Read it top to
bottom, run it once, and you have the whole scitex-arm idiom in muscle
memory before you touch the capsule.

```bash
make tutorial     # == make solve
```

## The one rule this example exists to teach

> **Ground every answer in what YOU computed — never in the capsule's
> README / published eval table.**

A number copied out of a published table was not derived from the raw
input on this machine, so it cannot be evidence-bound. It is a guess
wearing a lab coat, and the strict Clew gate rejects it.

The chain that makes an answer real:

```
input/predictions.csv  ->  YOU compute  ->  eval_scores.json  ->  Clew claim  ->  answers.json
   (raw input)             (@stx.session)    (COMPUTED source)     (grounded)      (verified only)
```

## What each piece demonstrates

| File | Scitexification stage | The lesson |
|---|---|---|
| `scripts/agent/01_compute_and_claim.py` | 1 (I/O) + 2 (session) + 4 (claims) | `stx.io.load`/`save` (tracked I/O), `@stx.session`, `clew.add_claim(source_file=<computed>)`, verify, compose `answers.json` from verified claims only. |
| `scripts/agent/02_make_figure.py` | 3 (figures) | A figure is DATA: `stx.io.save(fig, ...)` (never `plt.savefig`), figrecipe SCITEX style, mm-based sizing, `ax.stx_bar`. |
| `config/PARAMS.yaml` | 2 (config) | Magic numbers live in config, read as `CONFIG.<KEY>` — not hard-coded. |
| `Makefile` | — | `make solve` clean-DAG pattern; no `SHELL := /bin/bash`. |

## The two rules that make Clew lineage real

Both are load-bearing; getting either wrong yields `source_verified=False`
(NO_LINEAGE) and the gate blocks the answer:

1. **Write the source with `stx.io.save`, not `open()`/`json.dump`.** Only
   scitex-io's save/load notify the session tracker; raw file I/O is
   invisible to Clew.
2. **Compute + save + `add_claim` in ONE `@stx.session` main.** A claim
   registered in a separate, undecorated script has no owning session.

## Honest grounding

If you genuinely cannot ground an answer, emit it with `answer: null` and
a one-line `reason` — never silently drop it. A correct result has one
entry per question, some possibly `null`. Silent omission is the only
dishonest output.

## Verify it worked

After `make solve`:

- `scripts/agent/01_compute_and_claim_out/answers.json` — the verified answer(s).
- `clew verify --strict` exits `0` (every claim source-verified with lineage).
- `clew mermaid` shows a non-empty DAG: `predictions.csv -> 01_... -> eval_scores.json -> claim`.
