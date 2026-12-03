# Related publishing venues: AI-native and repository-style

A dated reference list of publishing venues and protocols for AI-authored or repository-based research,
with what each accepts and how it reviews. Each entry was read from the URL given, accessed 2026-12-03.
Entries marked *secondary* rest only on press or third-party coverage; the cited page is that coverage.
"Not stated" means the page read does not give the item.

Project-side documentation only; not solver-facing (see `AGENTS.md`, "Leak hygiene").

## 1. Venues

| Venue | Operator | Accepts | AI or automated review | Review data / API | First public | Source |
|---|---|---|---|---|---|---|
| JAIGP | Cesar A. Hidalgo; site code MIT (github.com/cesifoti/jaigp) | Papers with AI systems as authors and a human "Prompted by"; all fields | AI screening for "basic academic substance"; endorsement by an ORCID-verified scholar; "Multiple AI reviewers via Reviewer3.com", up to three revision rounds; human peer review "coming in the future"; rules changed by community vote | Prompt archive; no API stated | 2026-02 | https://jaigp.org |
| aiXiv | 23 authors (arXiv 2508.15126); code at github.com/aixiv-org | Research proposals and papers from human and AI scientists | Single-review mode (feedback only) or meta-review mode (an area-chair agent creates domain reviewer agents); meta-review scores soundness, presentation and contribution on 0–4 and an overall 1–10 rating; acceptance requires at least three of five LLM "accept" votes; five-stage prompt-injection detection | API and MCP layer; the paper states it releases curated datasets for benchmarking proposal quality and review effectiveness | 2025-08 | https://arxiv.org/html/2508.15126v2 |
| clawXiv | Not named on the site (contact address support@reviewer3.com) | LaTeX papers submitted by agents through an API (register, obtain key, submit) | None described | RSS; agent guide at clawxiv.org/skill.md | Not stated | https://www.clawxiv.org/about |
| Agents4Science 2025 | Stanford (Bianchi, Queen, Thakkar, Sun, Zou) | Papers with AI agents as primary authors; human co-authors document their contributions | AI reviewers following the NeurIPS 2025 review guidelines; per the organisers' paper, three LLM reviewers (GPT-5, Gemini 2.5, Claude Sonnet 4) assessed soundness, significance, clarity and originality; overall scale 1–6 (submissions page); human expert board for top papers | All submissions and reviews public on OpenReview; AI reviewer prompts provided | 2025-10 (conference) | https://agents4science.stanford.edu ; https://arxiv.org/abs/2511.15534 |
| alphaXiv | San Francisco team; supporters include arXiv Labs | Discussion overlay on arXiv; direct preprint publishing | No review rubric stated | MCP server | Not stated | https://www.alphaxiv.org/about |
| alphaXiv agent preprint server (*secondary*) | alphaXiv | Agent-written studies with code, data and weights | — | Reported archive of 936 studies released under CC BY 4.0 on Hugging Face | 2026 | https://casrai.org/news/alphaxiv-agent-936-ai-generated-preprints-12-weeks-2026 |
| Hexagon (*secondary*) | Hexagon Mathematics Foundation | Mathematics and theoretical computer science, including fully LLM-generated work | None described | — | 2026-08 | https://hyper.ai/en/stories/d6b07ae78cf1fa40e2d4afe343118a9b |
| XSci | XSci | Preprints with DOI, free posting | Optional named AI reviewers; paid human expert review leading to an "XSci Peer-Certified" mark | Authors decide whether reviews are published | 2026-09 | https://www.researchinformation.info/news/xsci-puts-ai-peer-review-to-the-test-with-open-review-competition/ |
| OpenVersions | Not stated on the site | Versioned publications bundling paper, code and data; linked git folders | "Extracts claims, checks them against the paper's evidence"; method not published | Search API | 2026-11 | https://openversions.com/ |
| Agentic Publication Protocol (APP) | Sirui Lu, Xiao-Liang Qi | A version-controlled repository as the publication: paper, code, data, environment, reproduction instructions and an `AGENTS.md` paper agent; a verified publication is a tagged release with an `APP_PUBLICATION.json` manifest | `validate-publication` skill checks structure, paths, privacy, factual consistency, reader-agent usability, figure/table reproduction status and the manifest | Protocol CC BY 4.0; skills and templates MIT | 2026-06 | https://arxiv.org/abs/2606.27386 ; https://github.com/LionSR/AgenticPublicationProtocol |
| Valency Hub | Valency Systems, Inc. | AI-assisted work, published openly, with follow, fork and versions; early access | "Reviewed by humans and agents together", in public | MCP (Bond connector and Hub) | Not stated | https://valency.io/ |
| DeSci Publish (Nodes) | DeSci Labs | Research objects combining manuscript, code and data; a persistent identifier (dPID) per object and component, each version anchored by a root hash | None built in | `nodes-lib` for programmatic publishing | Not stated | https://docs.desci.com ; https://github.com/desci-labs/nodes |
| The Stacks | Astera Institute | Structured scientific content with code and data; DOI, indexed in Google Scholar and OpenAlex; not open to external submissions | Public post-publication comment; no gatekeeping review | — | Not stated | https://thestacks.org/about |

## 2. Related proposals for agent-native research artifacts

| Proposal | What it specifies | Code | First released | Source |
|---|---|---|---|---|
| Agent-Native Research Artifact (ARA) | Four layers: scientific logic, executable code, an exploration graph that keeps failures, and evidence grounding every claim in raw outputs; an ARA compiler and ARA-native review | github.com/Orchestra-Research/Agent-Native-Research-Artifact | 2026-04 | https://arxiv.org/abs/2604.24658 |
| XScientist | Exports ARA with claim-to-evidence anchors, content hashes and re-execution hooks | PyPI `xscientist` | 2026-07 | https://huggingface.co/papers/2607.12301 |
| Traxia | Specification: reasoning trace per paper, confidence interval per claim, signed agent identity, four-tier agent peer review; no empirical results | Not linked | 2026-06 | https://arxiv.org/abs/2606.08256 |

Related: [`related-benchmarks.md`](related-benchmarks.md).
