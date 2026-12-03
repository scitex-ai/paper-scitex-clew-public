# scitex-scholar × scitex-clew — citation verification design

> Design proposal, not an implemented API reference. Validate function names,
> storage, and verification behavior against the current Scholar and Clew skills.
> The historical SQLite cache proposal below is not a current store instruction.

Status: **Draft** (pre-implementation, synthesizes reviewer feedback OPUS_09 / OPUS_12 / OPUS_13)

## Intent

Extend Clew's verification chain from experimental data and figures to **the bibliography itself**, so that every `\citep{}` in a manuscript produced by Clew is classified into one of three states: `VERIFIED / UNVERIFIABLE / CONTRADICTED`. The intent is attention-shifting for readers, reviewers, and authors — machine handles integrity, human judgment focuses on the small residual (`CONTRADICTED`).

## Threat model (narrowly scoped)

Clew + Scholar verify that **a bibliographic entry's metadata matches a canonical record in an indexed academic database**. We do not verify:

- **Content-level misuse of citation** (citing a real paper that does not actually support the claim made)
- **Truth of the canonical record itself** (if CrossRef has wrong metadata, the verification inherits that error)
- **Citations fabricated with valid DOIs** (hijacking a real DOI to point to a fake interpretation)

These are out of scope and must be stated as explicit limitations in the manuscript.

## Three-state verification

Binary (verified / fabricated) is wrong because recent legitimate preprints, editorials, and niche venues would false-flag. Three states split reader attention cleanly:

| State | Definition | Reader action |
|-------|------------|---------------|
| **✓ VERIFIED** | Canonical record found in a local academic database; metadata matches on the diff-fields (below) | skip — no attention needed |
| **? UNVERIFIABLE** | No record found. Does NOT imply fabrication; recent preprints, editorials, book chapters, grey literature, non-English venues routinely land here | same-as-today attention cost |
| **✗ CONTRADICTED** | Record found but metadata disagrees materially (see diff-fields) | **priority attention** — query author, likely error or hallucination |

**Key design property**: reducing the count of `CONTRADICTED` and `UNVERIFIABLE` is a visible manuscript quality metric.

## Diff-fields (what counts as "contradicted")

When a record is found, contradiction requires at least one of:

| Field | Comparison | Tolerance |
|-------|------------|-----------|
| `doi` | exact | 0 |
| `year` | exact | 0 |
| `first_author.family_name` | normalized (lowercase, strip accents) | 0 |
| `title` | Levenshtein normalized by length | ≥ 0.9 similarity |
| `venue` / `journal` | fuzzy + abbreviation-aware | ≥ 0.85 |

A mismatch on DOI or year alone triggers `CONTRADICTED`. Author or title mismatch below tolerance triggers `CONTRADICTED`. `UNVERIFIABLE` only applies when no record matches any of the above at all.

## Lookup pipeline (local-first)

```
bib entry
    │
    ▼
┌────────────────────────────┐
│ 1. Local OpenAlex mirror   │  (284M records; superset of formal publication + preprints + datasets)
└────────────────────────────┘
    │ miss
    ▼
┌────────────────────────────┐
│ 2. Local CrossRef mirror   │  (167M records; DOI-keyed, stricter)
└────────────────────────────┘
    │ miss
    ▼
┌────────────────────────────┐
│ 3. Live API fallback       │  (rate-limited, only if explicitly enabled)
└────────────────────────────┘
    │
    ▼
ResolutionResult
```

**Why OpenAlex first, CrossRef second**: OpenAlex has broader coverage; CrossRef is stricter. Cast wide net first, tighten second. Justifiable in one sentence in Methods.

**Why local-first**:
1. Rate limits on live APIs make batch verification impractical
2. Determinism — same bib compiled twice should verify the same
3. Offline compile
4. Versioned snapshots (below)

## Snapshot versioning

CrossRef / OpenAlex records **update** over time (metadata corrections, ORCID additions, etc.). A bare `resolution_hash = SHA-256(canonical)` becomes stale if the DB is re-mirrored.

**Mitigation**: record both

```python
{
    "resolution_hash": "sha256(canonical)",
    "snapshot_version": "openalex-local:2026-03-15",
    "snapshot_hash":    "sha256(db-file)",  # optional, sanity check
}
```

This lets a future reader reproduce the verification-at-time-of-submission even if the DB has since updated. Limitation — document in manuscript Discussion.

## API boundary

### scitex-scholar (PR A)

**New** public functions. Do not rename existing scholar APIs (keeps PR scope tight):

```python
from scitex_scholar import resolve, ResolutionResult

r: ResolutionResult = resolve(
    bib_entry: dict,                 # parsed BibTeX entry
    order: tuple = ("openalex-local", "crossref-local", "crossref-live"),
    strict: bool = False,            # if True, raise on CONTRADICTED
    snapshot_version: str | None = None,  # pin a specific DB snapshot
)

# ResolutionResult fields:
r.status           # "verified" | "unverifiable" | "contradicted"
r.confidence       # 0..1 (only meaningful if status != unverifiable)
r.source           # "openalex-local" | "crossref-local" | "crossref-live" | None
r.canonical        # dict | None — doi, title, authors, year, venue, abstract
r.diffs            # list[dict] — per-field diffs if status == contradicted
r.resolution_hash  # sha256(canonical_record) | None
r.snapshot_version # e.g. "openalex-local:2026-03-15"
```

Cached at `.scitex/scholar/cache.sqlite` keyed by `sha256(bib_entry_normalised)` so unchanged entries skip re-resolution.

### scitex-writer (claim API extension)

`claim_type` becomes a taxonomy:

```python
sw.claim.add(
    project_dir=...,
    claim_id="ref_Kapoor2024_Leakage",
    claim_type="citation",                       # NEW type
    value=resolution_result.as_dict(),           # full ResolutionResult
    source_file="paper/01_manuscript/contents/bibliography.bib",
    session_id=..., output_hash=...,
)
```

`claim_type="citation"` renders differently from `statistic / value`: `\vclaim{ref_X}` emits a badge (✓ / ? / ✗) inline next to the `\citep{X}` or on hover in the live HTML view.

### scitex-clew (object model)

5 object classes stay; citations are **Claim** subtype, not a new class. Keeps Methods §2.2 "five object classes" sentence intact.

## Paper integration (PR B)

### Results §3.6 (new — ~200 words, drafted pending real N)

```latex
\subsection{Reference Verification via scitex-scholar}

We integrated Clew with scitex-scholar to extend verification to
the manuscript's bibliography. Each reference is classified into
one of three states: VERIFIED (canonical record found in a local
academic database with consistent metadata), UNVERIFIABLE (absent
from indexed databases; a state that does not imply fabrication
and includes recent preprints and niche venues), and CONTRADICTED
(present but metadata disagrees, indicating probable error or
fabrication).

Lookup proceeds in order: local OpenAlex mirror
(\vclaim{openalex_n_records} records) $\rightarrow$ local CrossRef
mirror (\vclaim{crossref_n_records} records) $\rightarrow$ live APIs
as fallback. Each verified reference is recorded as a Clew Claim
with resolution\_hash = SHA-256(canonical\_record); the verification
state is rendered inline with each citation marker.

Applied to this manuscript's \vclaim{refs_total} references:
\vclaim{refs_verified} verified, \vclaim{refs_unverifiable}
unverifiable (typically recent editorials not yet indexed), and
\vclaim{refs_contradicted} contradicted.

Verification hashes are taken against versioned database snapshots
(\texttt{openalex-local:YYYY-MM-DD}); re-running verification after
database updates may yield newer canonical records and is recorded
as a new session.
```

### Discussion — limitations (add)

- Database coverage is not exhaustive; grey literature and non-English venues may legitimately appear `UNVERIFIABLE`.
- Citation misuse (real DOI, misapplied claim) is content-level, out of Clew's metadata-level threat model.
- DB updates shift canonical records; `snapshot_version` makes this explicit.

## Strict-mode compile

Default: `compile.sh -m` emits warnings for `CONTRADICTED`, PDF still builds.
Submission gate: `compile.sh -m --strict` fails on any `CONTRADICTED`.
Matches scitex-linter's `check / fix / lint-on-execute-strict` triad.

## Scope for arXiv v1

1. **PR A (scitex-scholar)**: `resolve(bib_entry) -> ResolutionResult` with local-first + cache + snapshot_version.
2. **PR B (paper-scitex-clew)**: `scripts/exp_scholar_citations.py` running PR A over all bib entries; `register_claims.py` registers `citation` claims; Results §3.6 added.
3. Narrow first pass: the 5 OPUS_01/OPUS_11 flagged references ([5][6][22][23][24]). Scaling to all ~39 entries after PR A confirms stable.

## Future-only (not arXiv v1)

- Subdivide `UNVERIFIABLE` → `unverifiable:recent / unverifiable:niche / unverifiable:no-metadata`
- L3 registry lookup (trusted-server canonical identifier)
- Hover UX tie-in (see issue #18): hover on `\citep{}` shows canonical record card
- Live paper reviewer deep-link: click badge → scholar_app canonical record view

## Preemptive Q&A for reviewers

| Concern | Response |
|---------|----------|
| DB itself could be wrong | Out of scope; Clew verifies bib↔canonical match, not canonical truth |
| Author could game with valid-DOI fabricated claim | Content-level, out of metadata threat model |
| Why not live API directly? | Rate limit, determinism, offline, snapshot versioning |
| Too many `?` badges in niche fields | Document coverage percentage explicitly; the `?` state exists precisely to avoid false-fabrication-flag |
