"""The reader's question, the answer schema, and answer parsing.

The question text is IDENTICAL for both conditions (``slice`` and ``raw``);
only the packet differs. A reader answers in ``ANSWER.json``:

    {"located_nodes": ["file:<path>" | "claim:<claim_id>", ...],
     "fault_class": one of FAULT_CLASSES,
     "explanation": "<why>",
     "confidence": 0.0 .. 1.0,
     "abstain": false}

``abstain: true`` (with no nodes) is always allowed: "I cannot tell" and
"nothing is wrong" are both honest answers; on a control item either is
correct, on a faulted item it is a miss (never a false alarm).
"""

from __future__ import annotations

import json
import os

from scripts._fault_eval._faults import C_PROJECT, CONTROLS, FAULTS

#: Reader-facing fault taxonomy. Coarser than E3's classes on purpose: a
#: reader can tell "an input changed" without knowing whether the input lies
#: inside the project; the E3 class is kept in the key for the breakdown.
FAULT_CLASSES = ("input_changed", "input_missing", "code_changed", "output_edited",
                 "wrong_source", "value_mismatch", "untracked_result", "none")  # fmt: skip
#: E3 class -> reader class (every E3 class and control is mapped).
READER_CLASS = {
    "altered_input": "input_changed",
    "external_changed": "input_changed",
    "external_missing": "input_missing",
    "code_edited": "code_changed",
    "stale_output": "output_edited",
    "wrong_binding": "wrong_source",
    "value_transcription": "value_mismatch",
    "transcription_text": "value_mismatch",
    "capture_loss": "untracked_result",
    **{c: "none" for c in CONTROLS},
}
assert set(READER_CLASS) == set(FAULTS) | set(CONTROLS)

ANSWER_FILE = "ANSWER.json"

CLASS_HELP = {
    "input_changed": "an input file (data or a file outside the project) changed after the result was made",
    "input_missing": "an input file the result was made from is missing",
    "code_changed": "a script, module or notebook changed after the result was made",
    "output_edited": "a result file was edited by hand after it was produced",
    "wrong_source": "a claim is bound to a file produced by a different (wrong) script",
    "value_mismatch": "a number in the manuscript claim differs from the result it cites",
    "untracked_result": "a claim cites a file that no recorded run produced",
    "none": "nothing is wrong",
}

QUESTION = f"""# Review task

This folder holds the material a reviewer received for a finished research
project. `CLAIMS.json` lists the project's manuscript claims: each claim's
id, where it appears in the manuscript, the value it states, and the result
file it cites. Records may show paths under `{C_PROJECT}/`, which was the
project root when the work was done.

At most one thing may be wrong with this project. Read the material and
decide which file or claim is wrong, and why. Do not modify any file in
this folder except `{ANSWER_FILE}`.

Write `{ANSWER_FILE}` (JSON) with exactly these keys:

- `located_nodes`: a list naming what is wrong, each entry `"file:<path>"`
  (a project-relative or absolute path) or `"claim:<claim_id>"`. Name the
  origin of the problem, not everything it affects. Empty when you abstain.
- `fault_class`: one of
{chr(10).join(f"  - `{k}`: {v}" for k, v in CLASS_HELP.items())}
- `explanation`: one or two sentences: why.
- `confidence`: a number from 0 to 1.
- `abstain`: `true` if you find nothing wrong or cannot tell (then
  `located_nodes` is empty), else `false`.
"""

#: Clew-condition packet: the provider report the review tools read, and the
#: file that tells the reader how its material is accessed. Fixed before any
#: live run with it (2026-11-19); the raw packet's material (``project/``)
#: needs no such note.
EVIDENCE_REPORT = "evidence-report.json"
REVIEW_FILE = "REVIEW.md"
REVIEW_TOOLS = ("live_paper_evidence_review", "live_paper_evidence_claim")
REVIEW_MD = f"""# Review of the registered claims

The claims in `CLAIMS.json` were checked against the project's recorded
provenance. The result is a review of every registered claim: its evidence
state (supported, not supported, registered but not checkable, or no
evidence graph), the reason, its cited source and locator, and its minimal
evidence graph. Claims that need inspection are listed first.

The review is served by two tools; give both
`evidence_report="{EVIDENCE_REPORT}"`:

- `{REVIEW_TOOLS[0]}`: the review of every registered claim;
- `{REVIEW_TOOLS[1]}` (with `claim_id`): the review of one claim.

`{EVIDENCE_REPORT}` is the report the tools read.
"""

#: JSON Schema (draft 2020-12) of ANSWER.json.
ANSWER_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["located_nodes", "fault_class", "explanation", "confidence", "abstain"],
    "properties": {
        "located_nodes": {"type": "array", "items": {"type": "string", "pattern": "^(file|claim):.+"}},
        "fault_class": {"enum": list(FAULT_CLASSES)},
        "explanation": {"type": "string"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "abstain": {"type": "boolean"},
    },
}  # fmt: skip


class AnswerError(ValueError):
    """The reader's answer does not follow the schema (scored as invalid)."""


def validate(ans) -> dict:
    """``ans`` checked against :data:`ANSWER_SCHEMA` (stdlib, no jsonschema dep)."""
    if not isinstance(ans, dict):
        raise AnswerError("answer is not a JSON object")
    keys = set(ANSWER_SCHEMA["properties"])
    missing, extra = keys - set(ans), set(ans) - keys
    if missing or extra:
        raise AnswerError(
            f"keys missing {sorted(missing)} / unexpected {sorted(extra)}"
        )
    nodes = ans["located_nodes"]
    if not isinstance(nodes, list) or not all(isinstance(n, str) and n.split(":", 1)[0] in ("file", "claim") and len(n.split(":", 1)) == 2 and n.split(":", 1)[1] for n in nodes):  # fmt: skip
        raise AnswerError(
            "located_nodes must be a list of 'file:<path>' / 'claim:<id>'"
        )
    if ans["fault_class"] not in FAULT_CLASSES:
        raise AnswerError(f"fault_class not in {FAULT_CLASSES}")
    if not isinstance(ans["explanation"], str):
        raise AnswerError("explanation must be a string")
    c = ans["confidence"]
    if isinstance(c, bool) or not isinstance(c, (int, float)) or not 0 <= c <= 1:
        raise AnswerError("confidence must be a number in [0, 1]")
    if not isinstance(ans["abstain"], bool):
        raise AnswerError("abstain must be a boolean")
    if ans["abstain"] and nodes:
        raise AnswerError("an abstaining answer names no nodes")
    return ans


def answer_text(ans: dict) -> str:
    """An answer as the text of ANSWER.json."""
    return json.dumps(ans)  # stx-allow: STX-IO006 (the reader's answer text)


def parse_answer(text: str | None) -> dict:
    """``{"valid": bool, "answer": dict | None, "error": str | None}`` from
    the raw ANSWER.json text. Never raises: an invalid answer is counted."""
    if text is None:
        return {"valid": False, "answer": None, "error": "no answer file"}
    try:
        ans = validate(json.loads(text))  # stx-allow: STX-IO006 (reader output text)
    except (ValueError, AnswerError) as exc:
        return {
            "valid": False,
            "answer": None,
            "error": f"{type(exc).__name__}: {exc}"[:300],
        }
    return {"valid": True, "answer": ans, "error": None}


def normalise_node(node: str, packet_roots: tuple[str, ...] = (), raw_packet: bool = False) -> str:  # fmt: skip
    """A reader's node in the key's form: ``file:/work/project/<rel>`` for a
    project file, ``file:<abs>`` outside the project, ``claim:<id>``.

    A path may be absolute under ``/work/project``, absolute under one of
    ``packet_roots`` (where the packet was staged for the reader), or
    relative. In a RAW packet the project sits in the packet's ``project/``
    folder, so a packet-relative ``project/<rel>`` names ``<rel>``; a path
    under ``/work/project`` is never re-interpreted."""
    kind, _, ref = node.partition(":")
    if kind == "claim":
        return f"claim:{ref.strip()}"
    p = ref.strip()
    packet_relative = not os.path.isabs(p)
    if p == C_PROJECT or p.startswith(C_PROJECT + "/"):
        p, packet_relative = p[len(C_PROJECT) :].lstrip("/") or ".", False
    else:
        for r in packet_roots:
            r = r.rstrip("/")
            if p == r or p.startswith(r + "/"):
                p, packet_relative = p[len(r) :].lstrip("/") or ".", True
                break
    if raw_packet and packet_relative and (p == "project" or p.startswith("project/")):
        p = p[len("project") :].lstrip("/") or "."
    if os.path.isabs(p):
        return f"file:{os.path.normpath(p)}"
    return f"file:{os.path.normpath(os.path.join(C_PROJECT, p))}"
