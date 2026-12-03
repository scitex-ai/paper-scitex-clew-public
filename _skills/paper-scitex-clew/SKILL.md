---
name: paper-scitex-clew
description: Maintain the Clew research repository's documentation, manuscript workflow, and provenance review while preserving research evidence and held-out cohort boundaries. Use for work on this paper; use package skills for generic SciTeX implementation.
---

# Work on paper-scitex-clew

This repository contains a draft manuscript and historical experiments.
Its claim chain is only partially verified. Begin with the
[repository overview](../../README.md) and load references needed for the task
from the [documentation index](../../docs/README.md).

## Choose the workflow

- **Documentation:** compare the active guide with source and executable
  interfaces. Renew misleading instructions and remove redundant material.
  Label preserved historical records and proposals; do not rerun experiments
  or rewrite evidence to make a documentation statement true.
- **Manuscript:** inspect the relevant sources under `.scitex/writer/` and
  the current build script. Keep compiling the PDF separate from verifying
  its claim chain. Claim registration changes researcher-owned records.
- **Provenance review:** identify the exact claims, recorded outputs,
  dependencies, and Sources being reviewed. Report verified, partial,
  missing, and changed evidence separately. Integrity is not scientific truth.
- **Harness or analysis:** load the installed SciTeX package skills and the
  project's current governance before changing the workflow. Read only the
  relevant technical references; inspect actual interfaces instead of
  trusting old commands or package versions.
- **Platform validation:** follow [the living-project gates](platform-validation.md).
  Use disposable project copies and synthetic users for web/store experiments;
  assess this paper's actual scientific provenance separately.

## Preserve the research boundary

Sources and Claims are researcher-defined. Documentation maintenance does
not authorize changing them, replacing measurements, or pruning failed evidence.
Cohorts B and C are held out during A-side development: do not inspect their
content, oracle answers, or failures to inform development changes. Read the
current governance in `.scitex/todo/tasks.yaml` before research iteration.
Keep operator scoring and oracle access outside solver containers.

The tracked SQLite artifacts are historical. Current packages adopting
`scitex_dev.store` use managed PostgreSQL through port 55432. Do not claim
that this project has migrated or reproduced an old run merely because a
new package imports. Record versions, commits, and store identity for a
new verification or measurement.

Use the shared `scitex_logging` contract for new utilities: diagnostics on
stderr, formatted human results on stdout, and plain machine output on
stdout. Return nonzero for failed checks.

## Finish with evidence

Report the changed scope, checks actually run, and remaining limitations.
Separate local working-tree changes, remote CI, public hosting, and deployed
runtime state. Do not describe a partial claim chain or a passing schema
check as a fully verified paper.
