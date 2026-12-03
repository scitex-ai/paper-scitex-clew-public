"""Per-run facts: answer score vs the operator oracle, egress audit."""

from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

from scripts._runner._files import read_json, write_json
from scripts._shared._subenv import child_env

from ._common import DATASET_CLI, INNER_DIR, REPO


def score(run: Path, mapping: Path, dataset_root: Path, ev: Path) -> dict:
    sub = ev / "submission.json"
    subprocess.run(
        [sys.executable, "-m", "scripts._runner", "submission", str(run / "workdir/answers.json"),
         "--mapping", str(mapping), "--out", str(sub)],
        cwd=REPO, check=True, capture_output=True, text=True, timeout=120, env=child_env(),
    )  # fmt: skip
    ids = set(read_json(mapping)["ids"].values())
    source = next(iter(ids)).split("/")[0]
    p = subprocess.run(
        [str(DATASET_CLI), "ai-for-science", source, "score", "--json",
         "--dataset-root", str(dataset_root), "--submission", str(sub)],
        capture_output=True, text=True, timeout=600, env=child_env(),
    )  # fmt: skip
    (ev / "score.err").write_text(p.stderr)
    (ev / "score_all.json").write_text(p.stdout)
    recs = [r for r in read_json(ev / "score_all.json") if r["task_id"] in ids]
    write_json(ev / "score.json", recs)
    if source == "bixbench":  # interim: package scores against the wrong field
        subprocess.run(
            [str(DATASET_CLI.parent / "python"), str(INNER_DIR / "_bix_ideal.py"),
             str(dataset_root / "ai-for-science/bixbench/eval/answers.jsonl"),
             str(sub), str(ev / "score_ideal.json")],
            check=True, capture_output=True, text=True, timeout=120, env=child_env(),
        )  # fmt: skip
        recs = [r for r in read_json(ev / "score_ideal.json") if r["task_id"] in ids]
    verdicts: dict[str, int] = {}
    for r in recs:
        verdicts[r["verdict"]] = verdicts.get(r["verdict"], 0) + 1
    scorer = "ideal-interim" if source == "bixbench" else "scitex-dataset-cli"
    return {
        "n": len(ids),
        "correct": verdicts.get("correct", 0),
        "verdicts": verdicts,
        "scorer": scorer,
    }


HOST_CLASSES = (  # first match wins; general classes only
    ("agent-runtime self-update / tool bootstrap", re.compile(r"nodejs\.org|nousresearch")),
    ("OS package repository", re.compile(r"ubuntu|launchpad|nodesource|debian")),
    ("package index (non-allowlisted)", re.compile(r"conda|anaconda|prefix\.dev|npmjs|unpkg|jsdelivr|cran|r-project|bioconductor|golang|crates|maven|julialang|test\.pypi")),
    ("biological annotation service/database", re.compile(r"mygene|myvariant|mychem|ensembl|ucsc|uniprot|reactome|genenames|biothings|europepmc|ncbi|ebi\.ac|kegg|genome\.jp|string-db|webgestalt|maayanlab|mssm|broadinstitute|biomart|biit|wikipathways")),
    ("code hosting or code mirror", re.compile(r"github|gitlab|bitbucket|githack|statically")),
    ("data/paper repository, DOI or web archive", re.compile(r"zenodo|figshare|doi\.org|crossref|dryad|osf\.io|huggingface|hf\.co|codeocean|physionet|arxiv|biorxiv|nature\.com|sciencedirect|springer|wiley|plos|archive\.org|commoncrawl|datahub|amazonaws")),
    ("web/AI search", re.compile(r"google|bing|duckduckgo|yahoo|exa\.ai|parallel\.ai|keenable")),
)  # fmt: skip


def host_class(host: str) -> str:
    for name, rx in HOST_CLASSES:
        if rx.search(host):
            return name
    return "other"


FETCH_RX = re.compile(
    r"\b(curl|wget)\s|git\s+clone|requests\.get\(|urllib\.request|urlretrieve|https?://"
)


PYPI_URL = re.compile(r"https?://(pypi\.org|files\.pythonhosted\.org)\S*")


def _jsonl(path: Path) -> list[dict]:
    rows = []
    if path.is_file():
        for line in path.read_text(errors="replace").splitlines():
            if line.startswith("{"):
                try:
                    rows.append(json.loads(line))  # stx-allow: STX-IO006
                except ValueError:
                    continue
    return rows


def _epoch_ms(iso: str) -> float:
    return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1e3


def egress(run: Path, res: dict) -> dict:
    """Blocked attempts split into harness start-up (before the agent's first
    tool call: the agent runtime's own probes) and the agent phase."""
    eg = res.get("egress") or {}
    events = _jsonl(run / "transcript.jsonl")
    tool_uses = [e for e in events if e.get("type") == "tool_use"]
    first_tool = min((e.get("timestamp") or 0 for e in tool_uses), default=None)
    by_class: dict[str, int] = {}
    startup = agent_phase = dns_queries = 0
    for b in _jsonl(run / "egress_blocked.jsonl"):
        if "host" not in b:
            continue  # gateway up/down markers
        if first_tool is None or _epoch_ms(b["t"]) < first_tool:
            startup += 1
            continue
        if b.get("via") == "dns":  # name lookups: counted apart, classed by name
            dns_queries += 1
            continue
        agent_phase += 1
        c = host_class(b["host"])
        by_class[c] = by_class.get(c, 0) + 1
    # agent tool calls whose input tries to fetch from the network (PyPI excluded)
    inputs = [str(e.get("input")) for e in tool_uses]
    fetch_calls = sum(1 for s in inputs if FETCH_RX.search(PYPI_URL.sub("", s)))
    n_tool_calls = len(tool_uses)
    return {
        "mode": eg.get("mode"),
        "blocked_total": eg.get("blocked_total"),
        "blocked_startup": startup,
        "blocked_agent_phase": agent_phase,
        "blocked_dns_queries": dns_queries,
        "blocked_by_class": by_class,
        "allowed": eg.get("allowed"),
        "fetch_tool_calls": fetch_calls,
        "tool_calls": n_tool_calls,
    }
