"""Dry-run readers: validate the scoring pipeline end to end, no model involved.

* ``oracle`` — reads the KEY (by design) and answers exactly: the planted
  node and its reader class; on a control it abstains. Every measure must
  come out perfect for it in both conditions.
* ``random`` — seeded per unit (``random.Random(f"{seed}|random|{unit}")``):
  abstains with probability 1/4, otherwise names one node drawn uniformly
  from the item's candidates (every claim and every project file) and a
  class drawn uniformly. It gives the chance level.

Each dry-run unit is written in the SAME layout a SAC run leaves
(``result.json`` + ``workdir/ANSWER.json`` + ``workdir_manifest.json``) and
read back through ``_outcome.from_sac_run``, so the live path is the one
exercised. Times and token counts of a dry run are SYNTHETIC (derived from
the packet's text size: a reader that reads everything) and marked so.
"""

from __future__ import annotations

import random
import shutil
from pathlib import Path

from scripts._runner._files import write_json

from ._outcome import from_sac_run
from ._question import ANSWER_FILE, FAULT_CLASSES, READER_CLASS

READERS = ("oracle", "random")


def oracle_answer(meta: dict) -> dict:
    cls = READER_CLASS[meta["fault"]]
    if cls == "none":
        return {"located_nodes": [], "fault_class": "none", "explanation": "nothing is wrong",
                "confidence": 1.0, "abstain": True}  # fmt: skip
    return {"located_nodes": [meta["node"]], "fault_class": cls,
            "explanation": "oracle: the planted node", "confidence": 1.0, "abstain": False}  # fmt: skip


def random_answer(meta: dict, unit_id: str, seed: int) -> dict:
    rng = random.Random(f"{seed}|random|{unit_id}")
    if rng.random() < 0.25 or not meta.get("candidates"):
        return {"located_nodes": [], "fault_class": "none", "explanation": "random: abstain",
                "confidence": round(rng.random(), 3), "abstain": True}  # fmt: skip
    return {"located_nodes": [rng.choice(meta["candidates"])], "fault_class": rng.choice(FAULT_CLASSES),
            "explanation": "random", "confidence": round(rng.random(), 3), "abstain": False}  # fmt: skip


def run_unit(reader: str, unit: dict, meta: dict, run_dir: Path, seed: int) -> dict:
    """Write one dry-run unit in the SAC run layout; return its outcome."""
    ans = oracle_answer(meta) if reader == "oracle" else random_answer(meta, unit["unit_id"], seed)  # fmt: skip
    shutil.rmtree(run_dir, ignore_errors=True)
    (run_dir / "workdir").mkdir(parents=True)
    write_json(run_dir / "workdir" / ANSWER_FILE, ans)  # what a reader writes
    (run_dir / "workdir" / "DONE").write_text("done\n")
    text = (meta["packets"][unit["condition"]] or {}).get("text_bytes") or 0
    write_json(run_dir / "result.json", {
        "run_id": unit["unit_id"], "launcher": f"dryrun:{reader}", "synthetic": True,
        "completion": {"reason": "done", "t_done_s": round(1 + text / 50_000, 2)},
        "agent_wall_s": round(31 + text / 50_000, 2),
        "hermes_usage": {"token_totals": {"input_tokens": text // 4, "output_tokens": 200,
                                          "cache_read_tokens": 0, "reasoning_tokens": 0}}})  # fmt: skip
    write_json(run_dir / "workdir_manifest.json", {"diff": {"added": [ANSWER_FILE, "DONE"], "deleted": [], "modified": []}})  # fmt: skip
    out = from_sac_run(unit, run_dir)
    out.update(launcher=f"dryrun:{reader}", synthetic=True)
    return out
