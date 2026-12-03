# Dogfood findings — using SciTeX/Clew on this paper (observed, public-safe)

Living record of friction found while preparing this repository with the
SciTeX workflow itself. Each entry distinguishes **observed failure**,
**proposed owner correction**, **actual validation**, and **NOT_RUN** steps.
No private runtime, control-plane, or personal history appears here.

## F1. No authenticated GitHub route from this manager worktree — OBSERVED

- Observed: from this worktree, `git ls-remote origin` fails (no
  credentials); no credential helper configured; `gh` not logged in; no
  tokens in the environment. This scope is this worktree's GitHub
  origin/caller only — not all repository routes; Apps and Infra are
  separately finding the canonical SciTeX publication route. Local doc
  stacks cannot be pushed or opened as PRs from here.
- Proposed owner correction: provide the normal authenticated push path
  (or push on the manager's behalf) for the owned feature branch.
- Actual validation: NOT_RUN — awaiting the route; will publish and read
  back immediately when it arrives.
- Reusable workflow candidate (NOT a standard): pre-push auth checklist
  (helper present? `gh auth status` clean? `ls-remote` succeeds?) run
  before promising publication.

## F2. Root LICENSE file absent while README names AGPL-3.0 — OBSERVED

- Observed: this source branch's repository root carries no LICENSE file;
  the README's License section points at one. The canonical target may
  differ — branch observation only.
- Proposed owner correction: project-lead decision — add the intended
  license text or correct the README pointer. Not asserted by contributors;
  not a new license/CLA grant, and not a blocker for already authorized docs.
- Actual validation: NOT_RUN — licensing applicability separately unresolved.

## F3. Ledger evidence links point at unpushed commits — OBSERVED

- Observed: contribution-ledger evidence links cite local-only commits,
  which resolve here but not publicly yet. A historical-path mismatch was
  found and corrected (as-committed paths restored with relocation note);
  public evidence readback is pending.
- Proposed owner correction: none needed beyond F1 — but push alone does
  not make evidence valid: the exact pinned commit/path AND the actual
  canonical public target must both resolve. Original local history may
  remain separate from a minimal docs transfer.
- Actual validation: NOT_RUN — verifies at push readback.

## F4. Claim/path inventory is link coverage, not study denominator — OBSERVED (method)

- Observed while mapping: a claim→path presence map answers "is the
  artifact linked?" but cannot supply the H1 eligible task-pair/runset
  denominator, which needs frozen inputs and an admitted scorer.
- Proposed owner correction: none — keep the two denominators distinct in
  all future manifests (already encoded in the pilot template).
- Actual validation: NOT_RUN — no runset exists yet.

## F5. `clew bundle verify` reported a false OK for a stale bundle — OBSERVED, FIXED (clew 0.38.1)

- Observed (2026-11-28): commit `fa29137` on a topic branch, in a linked
  worktree, carried a stale `.scitex/clew/evidence-bundle.json`. It still
  pinned the old sha256 of 7 regenerated files. Running
  `clew bundle verify <worktree>/.scitex/clew/evidence-bundle.json`
  (scitex-clew 0.37.3) printed `[OK] 69/69 match` and exited 0. The agent
  harness's `BASH_ENV` had moved the shell into the main checkout, which
  still held the old files. The self-proof on a fresh clone of the same
  commit failed at Box 1 `bundle verify` (7 files differ).
- Root cause: without `--project-root`, `clew bundle verify` and
  `clew bundle rerun` hashed the files under the working directory
  (`--project-root` defaulted to `.`) instead of the bundle's own project.
  The text output did not name the tree it had checked.
- Owner correction: scitex-clew #257 (fix), released in 0.38.1 (#259). The
  default root is now the bundle's own project (`<root>/.scitex/clew/…`,
  else its git work tree). If that root differs from the working
  directory's project, the command exits 2 (`ambiguous project root`)
  instead of guessing. Every bundle verb prints `project root: <path>
  (<rule>)`. This repository pins 0.38.1 in `requirements-dev.lock` and the
  solver image.
- Effect on reported results: none. The self-proof runs `bundle verify`
  inside the fresh clone, so the working directory was the bundle's own
  project, and the false OK could not occur there. It now also passes
  `--project-root` explicitly, as the Makefile's `evidence-bundle` target
  already did (`--project-root "$(ROOT)"`). The stale bundle was
  re-exported before PR #308 merged. The paper's store-free `check-bundle`
  rule (`scripts/_enforce/_bundle_fresh.py`) reads files relative to the
  checkout that contains the module, never the cwd or the git common dir,
  so a linked worktree is checked against its own files.
- Actual validation: the passing self-proof for this pin bump (see the PR
  that added this entry).

## Needed inputs (from owners, to unblock next steps)

1. Actual canonical Git/project publication target and readback (unblocks F1, F3).
2. Licensing applicability for this paper repository — separately unresolved source finding; docs need no new license approval (unblocks F2 as decided).
3. Admitted scorer + frozen input revision (unblocks any pilot beyond template).

## NOT_RUN scientific steps (explicitly not started)

No solver runs, scorer jobs, dataset fetches, repeat measurements, or
publication. Phase-2 chain stays gated on isolated runtime, frozen inputs,
admitted scorer/budget, ledger, and observers.
