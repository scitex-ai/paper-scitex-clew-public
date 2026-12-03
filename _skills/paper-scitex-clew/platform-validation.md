# Validate the paper as a living platform example

Use this repository as the researcher-facing case, with a disposable copy
for actions that change files or record new provenance. Never substitute
synthetic test results for this paper's scientific evidence. Keep Sources,
Claims, historical runs, and held-out cohorts unchanged.

| Gate | Required evidence |
|---|---|
| Public repository | The project, manuscript paths, and intended public files resolve on the hosted project page |
| Current environment | Exact project/server commits, imported package origins, resolved dependencies, and writer vendor/runtime stamps |
| Writer | An updated scratch workspace preserves curated inputs, the normal build and strict artifact check exit zero, and a fresh PDF displays current runtime provenance |
| Research workflow | An authenticated researcher opens the intended project and performs scoped editing/analysis/compilation in a disposable copy |
| Clew | Claims trace to recorded outputs and Sources; missing, changed, frozen, unsourced, and partial evidence stays visible |
| Privacy | Synthetic users cannot read/write each other's rows or metadata, including through concurrent HTTP requests and the actual pool |
| Interface | Desktop/mobile checks include visible content and failures, not just an HTTP 200 |

A deployed page, a built PDF, a valid schema, and a complete claim chain are
different gates. Record passed, failed, skipped, and unavailable separately.
Writer may produce a readable PDF before its strict artifact check rejects
undefined claim IDs or placeholders. PDF existence and a successful TeX
stage do not establish that the normal Writer build passed. Diagnose absent
researcher definitions separately from engine or derivation defects; do not
invent definitions or weaken the check to make the build pass.
An old SQLite archive does not become a current PostgreSQL record merely
because the package version changes. Import requires ownership and scope
mapping plus an explicit, reviewable migration; preserve the archive.

For platform fixes, load the Hub/Clew/Writer owning skills. Use the Hub
Clew-store workflow for synthetic HTTP/store tests before enabling a shared
deployment. Record run time, input/output hashes, package/source revisions,
store identity without credentials, and test artifacts in private runtime
storage. Public documentation should contain the reusable workflow rather
than host-specific secrets, operator evidence, or a mutable pass tally.

GUI validation must use the leaf-owned `scitex_clew._django` plugin via `scitex-sdk`, with the same templates/assets in standalone and mounted modes. Hub owns generic authorization and hosting. Validate the package wheel and browser interactions; HTTP 200 alone does not prove that the living research workflow works. Native mobile clients remain future work.
