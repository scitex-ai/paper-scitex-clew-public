# paper-scitex-clew (public mirror)

Research repository for **Record Forward, Verify Backward: automatic
provenance capture and claim-level verification for computational
research**, by Yusuke Watanabe and David B. Grayden, University of Melbourne.

Clew links manuscript claims to recorded computation and source data. It
checks recorded integrity and provenance; it does not establish that a
scientific conclusion is correct. This repository contains a draft manuscript
and experiment records. Its claims are not all verified.

## Read the paper

- [Manuscript (PDF)](.scitex/writer/01_manuscript/manuscript.pdf)
- [Supplementary material (PDF)](.scitex/writer/02_supplementary/supplementary.pdf)

Both are compiled from the sources in this repository (`make compile`). They
are a draft; no preprint has been posted.

## This is a mirror

> This is an exported mirror; development happens privately; issues welcome.

This repository is a **read-only, one-way mirror**. Development happens in a
private repository; each commit here is one export of a private `develop`
commit, and its message names that commit and its tag. Pull requests and
issues opened here are read, but changes are made upstream and arrive with
the next export.

The export leaves out material that must not be published: held-out
benchmark cohorts and their solver logs, quarantined runs, third-party papers,
copied third-party agent skills, and agent session logs. Paths that refer to
them may therefore point at files that are not here.

A few internal host names that code and tests must name are replaced by
neutral placeholders (for example `fleet-store-host`). Each export commit
lists the files changed this way; their content, and so their hashes, differ
from the private commit that the evidence bundle describes.

## Versions

| Tag | Marks |
|---|---|
| `paper-vX.Y` | A manuscript state. `Y` for revisions of the same draft, `X` for a new submission round. |
| `abstract-<venue>-<yyyymmdd>` | The state an abstract was submitted from, e.g. `abstract-computing-life-2027-20261203`. |

A tag here carries the same name as the private tag it was exported from. A
tag is not a preprint; no preprint has been posted.

## Repository layout

| Path | Contents |
|---|---|
| `paper/` → `.scitex/writer/` | Manuscript, bibliography, figures, and claim definitions |
| `scripts/` | Analysis, cohort harness, scoring, and manuscript utilities |
| `data/` | Recorded experiment outputs and data references |
| `runs/` | Tracked run summaries |
| `.scitex/clew/` | Retained Clew artifacts, including historical SQLite state |
| `docs/` | Research contracts, design notes, and decision records |
| `_skills/` | Project workflow guidance |

## How to cite

No preprint or DOI exists yet. Cite this repository at its tagged version;
[`CITATION.cff`](CITATION.cff) holds the same record (GitHub's "Cite this
repository" button reads it).

```bibtex
@software{watanabe_grayden_2026_record_forward_verify_backward,
  author  = {Watanabe, Yusuke and Grayden, David B.},
  title   = {Record Forward, Verify Backward: automatic provenance capture
             and claim-level verification for computational research},
  year    = {2026},
  month   = dec,
  version = {paper-v0.1},
  url     = {https://github.com/scitex-ai/paper-scitex-clew-public},
  license = {AGPL-3.0-only AND CC-BY-4.0}
}
```

## License

- **Code** (scripts, harness, tests, configuration): AGPL-3.0. See
  [`LICENSE`](LICENSE).
- **Manuscript text and figures** (`paper/` → `.scitex/writer/` manuscript,
  supplementary and revision content):
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- **Third-party material** keeps its own license: vendored files that carry
  their own `LICENSE`, cited papers, and benchmark data (CORE-Bench,
  BixBench, BioMysteryBench) remain under their owners' terms.

## Related packages

[scitex-clew](https://github.com/scitex-ai/scitex-clew),
[scitex-io](https://github.com/scitex-ai/scitex-io),
[scitex-session](https://github.com/scitex-ai/scitex-session),
[scitex-writer](https://github.com/scitex-ai/scitex-writer),
[figrecipe](https://github.com/scitex-ai/figrecipe).
