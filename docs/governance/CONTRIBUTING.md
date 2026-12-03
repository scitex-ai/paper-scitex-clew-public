# Contributing to paper-scitex-clew

This repository holds the Clew paper project: manuscript sources, experiment
scripts, data summaries, and study protocols. It is open for paper R&D
participation — canonical project page:
https://scitex.ai/ywatanabe/paper-scitex-clew. Everyone gets a fair
chance to write and review; see [AUTHORSHIP.md](AUTHORSHIP.md) for how
contributions relate to authorship. Current study background:
[../study-plans/h1-h2-protocol.md](../study-plans/h1-h2-protocol.md)
and
[../study-plans/reproducibility-retention-map.md](../study-plans/reproducibility-retention-map.md).

## What belongs here

- Research docs, study protocols, experiment scripts, figure recipes,
  manuscript passages, and their provenance records.
- Truthful status labels on everything: **planned**, **recorded**
  (historical), or **verified** (independently evidenced).

## What does not belong here

- Package, Hub, Writer, template, or backend implementation changes — those
  live in their owning repositories; report defects to the owning leads.
- Private or sensitive material: patient/clinical data, credentials, tokens,
  operator or internal runtime records, unpublished private manuscripts.
- Results presented as verified when they are planned or historical.

## How to propose a change

1. Open an issue or propose a focused change on a `feature/<topic>` branch.
2. Keep changes small and reversible; one concern per pull request.
3. PRs describe: what changed, which status label applies, and what evidence
   backs any factual claim. No auto-merge on green CI alone for scientific
   content — a human review of the science is required. Evidence checklist
   for factual claims: source and input versions, requested vs effective
   parameters, performed checks/commands with outcomes, and
   artifact/provenance links each carrying its evidence status.
4. Do not force-push, rewrite shared history, or touch other owners' paths.

## License and contributor agreement

Licensing and any contributor-agreement requirements are maintainer-owned
decisions, not rules set by this file. The applicable project license and
whether a contributor agreement applies to this paper repository are
confirmed by the project lead per contribution; the vendored Writer
package keeps its own separate CONTRIBUTING/CLA for Writer development,
which is preserved as-is and does not govern paper participation here.
(Maintainer note: the repository root currently carries no LICENSE file
although the README names AGPL-3.0 — an owner decision is pending; this
file asserts nothing new.)

## Conduct

Assume good faith and review the work rather than the person. Technical
disagreements about the science or the change stay on the record in the
pull request. Eligibility, order, consent, and dispute matters are not
litigated in public threads — they use private team records under
[AUTHORSHIP.md](AUTHORSHIP.md), which publishes only agreed attributions;
never unilateral action.
