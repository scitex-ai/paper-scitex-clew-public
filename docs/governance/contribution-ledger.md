# Contribution ledger — paper-scitex-clew

A maintainable record of who contributed what, using the
[CRediT taxonomy](https://credit.niso.org). Ledger entries are **evidence
links**, not authorship decisions: authorship and order follow
[AUTHORSHIP.md](AUTHORSHIP.md), never commit counts or ledger position.

## CRediT roles (reference)

Conceptualization · Methodology · Software · Validation · Formal analysis ·
Investigation · Resources · Data curation · Writing – original draft ·
Writing – review & editing · Visualization · Supervision · Project
administration · Funding acquisition.

## Human contributors

Only confirmed human contributors appear here, with their confirmed roles,
evidence, and confirmation dates. No names are invented and none are
assigned by maintainers; contributors add their own rows (or request
addition with consent). Eligibility deliberations, criteria status, order
negotiations, and individual consent records stay in private team records;
only eventually agreed attribution and order, with consent, are published.

| Date confirmed | Contributor | CRediT role(s) | Evidence link |
|----------------|-------------|----------------|---------------|
| _(pending — template only; no rows yet)_ | | | |

## Entry template

Copy the row below for each new contribution. One row per contributor per
coherent unit of work; keep it factual and link evidence, not adjectives.

```
| YYYY-MM-DD | name (affiliation/role) | Role1, Role2 | path/to/evidence @ <commit> |
```

Rules:

- Evidence links must resolve: a file path plus the commit that contains it.
- Multiple and shared roles are allowed; each contributor confirms their
  own row. Roles alone grant neither authorship nor position.
- Order of rows is chronological and carries no rank meaning.
- Acknowledgements consent is recorded in the submission notes, not here.

## Automated-tool provenance (not human authorship)

Commits drafted with automated tooling are recorded here for traceability,
with human scientific review and accountability pending. Tool records carry
no CRediT roles and no authorship weight.

| Date | Tool / version | Purpose | Evidence link | Human review |
|------|----------------|---------|---------------|--------------|
| 2026-10-03 | paper-scitex-clew manager session | H1/H2 protocol methods draft | `docs/study-plans/h1-h2-protocol.md` @ `63f134e` | pending |
| 2026-10-03 | paper-scitex-clew manager session | Reproducibility/retention map draft | `docs/study-plans/reproducibility-retention-map.md` @ `4131a2b` | pending |
| 2026-10-03 | paper-scitex-clew manager session | Pilot manifest template draft | `docs/study-plans/pilot-manifest-template.md` @ `c7fb985` | pending |
| 2026-10-03 | paper-scitex-clew manager session | Governance docs + checklist alignment | `CONTRIBUTING.md`, `AUTHORSHIP.md`, `docs/contribution-ledger.md` @ `0506ae2`/`3e0b2fd` (paths as committed; relocated to `docs/governance/` in `328f516`) | pending |
