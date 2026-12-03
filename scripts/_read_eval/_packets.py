"""Two reader packets per E4 item, built from an E3 planted copy.

An item is one E3 copy (one planted fault, or a control) of one E3 project.
E3 does not keep its copies' workdirs, so the copy is RE-MADE from the E3
base (kept: ``<E3 root>/<project>/base`` + its database): the base workdir,
home and /tmp are copied into the E4 work dir and the base database is
cloned (``createdb -T``), then E3's recorded plant (``plan.json``) is
replayed with E3's own in-container planter. Nothing under the E3 root is
written. The copy's verdict is compared with the one E3 recorded for it
(``reproduces_e3``).

Packets (``<out>/items/<item_id>/{slice,raw}/``), same top level in both:

* ``QUESTION.md``   the question (identical text, ``_question.QUESTION``)
* ``CLAIMS.json``   the manuscript claims as registered after the plant
                    (id, manuscript location, stated value, structured value,
                    cited source file, locator): what the paper says
* ``slice/evidence-report.json``  Clew's evidence report (``_inner``), and
  ``slice/REVIEW.md`` (``_question.REVIEW_MD``): the review over it --
                    every registered claim's evidence state, reason, source
                    and minimal evidence graph -- is SERVED to the reader by
                    scitex-live-paper's MCP tools (``_launch.CLEW_MCP``), so a
                    per-claim request is a logged tool call. (Packets built
                    before 2026-11-19 pilot 3 held the rendered export
                    ``review.{json,txt}`` instead.)
* ``raw/project/``  the project as it is on disk: scripts, data, configs,
                    session run dirs with their logs and stdout/stderr,
                    outputs; WITHOUT ``.git`` (a diff against the last commit
                    would point at the planted file without reading
                    anything), without Clew's own artefacts (``.scitex/``),
                    without the MANUSCRIPT files (:func:`manuscript_only`)
                    and without the solver HARNESS's files
                    (:func:`harness_files`: the arm's AGENTS.md, DONE)

The manuscript is given ONCE, as ``CLAIMS.json``, in both conditions. A file
that is a claim's manuscript location (``file_path``) and no claim's source is
the manuscript itself (e.g. a solver's ``answers.json`` or ``paper.tex``); a
transcription plant edits the registered claim, not that file, so a raw copy
would show the un-planted number next to the planted one -- a cue only raw
readers would get (live pilot 2026-11-19, unit ``uff34b67bf096``). A
manuscript file that is also a claim's source is a pipeline node and is kept.

Neither packet may hold dataset operator material: :func:`operator_material`
refuses any scitex-dataset operator/oracle file name and any file
byte-identical to a file of a given dataset ``eval/`` dir.

Both packets get every file's mtime set to one fixed time (a plant would
otherwise be the newest file), and harness marks a plant leaves in a file
are neutralised (:func:`neutralise`); any remaining harness token is
reported per packet (:func:`leak_scan`), never silently kept.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
from pathlib import Path

from scitex_dataset.ai_for_science._solver_project import (
    OPERATOR_FILE_NAMES,
    UPSTREAM_ORACLE_NAMES,
)
from scripts._fault_eval._build import base_db, ctr
from scripts._fault_eval._copy import _CLONE_LOCK, overlay_ro, run_inner
from scripts._fault_eval._faults import C_PROJECT
from scripts._fault_eval._plantlib import EDIT_MARK, TWIN_PRELUDE
from scripts._runner import _store
from scripts._runner._files import read_json, write_json

from ._question import QUESTION, REVIEW_FILE, REVIEW_MD

E4_INNER = Path(__file__).resolve().parent
#: Excluded from the raw packet (see module docstring).
RAW_EXCLUDE = (".git", ".scitex")
#: Where every solver harness puts its arm instruction file and its finish
#: marker (``_sac_runner._driver.stage_project``; the finish protocol).
ARM_FILE_NAME = "AGENTS.md"
DONE_NAME = "DONE"


class HarnessFileError(RuntimeError):
    """A top-level AGENTS.md that is no arm's file (never silently kept)."""


def harness_files(workdir: Path, arm_files=None) -> list[str]:
    """Top-level files of a solver workdir the HARNESS put there, not the
    project: the arm's AGENTS.md (byte-identical to an arm's ``agents_md``,
    ``scripts/_runner/arms.yaml``) and the finish marker DONE. An arm file
    under review would tell a raw reader which arm made the project, which
    the slice reader never sees (live pilot 2026-11-19, §4). A top-level
    AGENTS.md that matches no arm file is refused, not guessed about."""
    if arm_files is None:
        from scripts._runner._arms import load_arms

        arm_files = [a.agents_md for a in load_arms().values() if a.agents_md]
    digests = {_sha256(Path(p)) for p in arm_files}
    out = []
    md = workdir / ARM_FILE_NAME
    if md.is_file():
        if _sha256(md) not in digests:
            raise HarnessFileError(
                f"{md}: a top-level {ARM_FILE_NAME} that is no arm's file"
            )
        out.append(ARM_FILE_NAME)
    if (workdir / DONE_NAME).is_file():
        out.append(DONE_NAME)
    return out


#: Every packet file's mtime (2026-01-01T00:00:00Z).
FIXED_MTIME = 1_767_225_600
#: Claim fields a manuscript reader sees (registration fields, no hashes).
CLAIM_FIELDS = ("claim_id", "file_path", "line_number", "claim_type", "claim_value",
                "value", "source_file", "source_keys")  # fmt: skip
#: Harness tokens that must not reach a reader (checked in every text file).
LEAK = re.compile(r"E3 plant|_e3_|\b_e3\b|\._e3\b|\(E3\b|\bE4\b")


def _neutral_prelude(prelude: str) -> str:
    """The twin prelude with the same behaviour and no harness marks:
    comment-only lines dropped, harness-named identifiers renamed."""
    lines = [ln for ln in prelude.splitlines(keepends=True) if not ln.lstrip().startswith("#")]  # fmt: skip
    out = "".join(lines)
    for a, b in (("_e3_perturb", "_adjust"), ("_e3_patch", "_setup_io"), ("._e3", "._wrapped"), ('"_e3"', '"_wrapped"')):  # fmt: skip
        out = out.replace(a, b)
    return out


NEUTRAL = ((TWIN_PRELUDE, _neutral_prelude(TWIN_PRELUDE)), (EDIT_MARK, "# revised"))


def neutralise(text: str) -> tuple[str, list[str]]:
    """``text`` with every known plant mark replaced by a neutral equivalent
    that behaves the same; and which marks were replaced."""
    done = []
    for mark, neutral in NEUTRAL:
        if mark in text:
            text = text.replace(mark, neutral)
            done.append(mark.strip().splitlines()[0][:40])
    return text, done


def _texts(root: Path):
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink():
            try:
                yield p, p.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue


def leak_scan(root: Path) -> list[str]:
    """Packet-relative paths whose name or text holds a harness token."""
    hits = {str(p.relative_to(root)) for p, t in _texts(root) if LEAK.search(t)}
    hits |= {str(p.relative_to(root)) for p in root.rglob("*") if LEAK.search(p.name)}
    return sorted(hits)


def fix_mtimes(root: Path) -> None:
    for p in [root, *root.rglob("*")]:
        os.utime(p, (FIXED_MTIME, FIXED_MTIME), follow_symlinks=False)


def size(root: Path) -> dict:
    """Files and bytes of a packet (symlinks counted as links, not targets)."""
    files = [p for p in root.rglob("*") if p.is_file() and not p.is_symlink()]
    text = sum(len(t.encode()) for _, t in _texts(root))
    return {"files": len(files), "bytes": sum(p.stat().st_size for p in files), "text_bytes": text}  # fmt: skip


def manuscript_claims(claims: list[dict]) -> list[dict]:
    out = []
    for c in sorted(claims, key=lambda c: c["claim_id"]):
        row = {k: c.get(k) for k in CLAIM_FIELDS}
        src = row.get("source_file") or ""
        if src.startswith(C_PROJECT + "/"):
            row["source_file"] = src[len(C_PROJECT) + 1 :]
        out.append(row)
    return out


def _in_project(path: str | None) -> str | None:
    """A ``/work/project/<rel>`` or relative path as ``<rel>``; a path
    outside the project (or none) -> None."""
    if not path:
        return None
    if path.startswith(C_PROJECT + "/"):
        return path[len(C_PROJECT) + 1 :]
    return None if path.startswith("/") else path


def manuscript_only(claims: list[dict]) -> list[str]:
    """Project-relative manuscript files that are no claim's source."""
    locs = {_in_project(c.get("file_path")) for c in claims} - {None}
    srcs = {_in_project(c.get("source_file")) for c in claims} - {None}
    return sorted(locs - srcs)


def _sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def operator_material(packet: Path, eval_dirs=()) -> list[str]:
    """Packet-relative paths that are dataset operator material: a
    scitex-dataset operator/oracle file name, or a byte copy of a file under
    any of ``eval_dirs``."""
    names = OPERATOR_FILE_NAMES | UPSTREAM_ORACLE_NAMES
    digests = {_sha256(p) for d in eval_dirs for p in Path(d).rglob("*")
               if p.is_file() and not p.is_symlink() and p.stat().st_size}  # fmt: skip
    hits = []
    for p in sorted(packet.rglob("*")):
        if p.name in names or (digests and p.is_file() and not p.is_symlink()
                               and p.stat().st_size and _sha256(p) in digests):  # fmt: skip
            hits.append(str(p.relative_to(packet)))
    return hits


class OperatorMaterialError(RuntimeError):
    """A reader packet holds dataset operator material (paths only)."""


def item_id(seed: int, project: str, copy_id: str) -> str:
    """Blinded item id: names neither the project nor the fault."""
    return "i" + hashlib.sha256(f"{seed}|{project}|{copy_id}".encode()).hexdigest()[:10]


def write_packets(item_dir: Path, workdir: Path, exp: dict, slice_src: Path,
                  eval_dirs=(), arm_files=None) -> dict:  # fmt: skip
    """Both packets of one item from a planted copy's workdir and export
    (``slice_src``: the reviewer export, copied to the slice packet's top
    level). Refuses (:class:`OperatorMaterialError`) a packet holding
    dataset operator material."""
    claims = manuscript_claims(exp["claims"])
    manuscript = manuscript_only(exp["claims"])
    harness = harness_files(workdir, arm_files)
    out: dict = {}
    for cond in ("slice", "raw"):
        d = item_dir / cond
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        (d / "QUESTION.md").write_text(QUESTION)
        write_json(d / "CLAIMS.json", claims)
        if cond == "slice":
            shutil.copytree(slice_src, d, dirs_exist_ok=True)
            (d / REVIEW_FILE).write_text(REVIEW_MD)
        else:
            top = workdir.resolve()
            shutil.copytree(workdir, d / "project", symlinks=True,
                            ignore=lambda s, n, top=top: {x for x in n if x in RAW_EXCLUDE} if Path(s).resolve() == top else set())  # fmt: skip
            for rel in [*manuscript, *harness]:
                p = d / "project" / rel
                if p.is_file() or p.is_symlink():
                    p.unlink()
        bad = operator_material(d, eval_dirs)
        if bad:
            raise OperatorMaterialError(
                f"{cond} packet holds dataset operator material: {bad}"
            )
        neutralised = []
        for p, t in _texts(d):
            new, done = neutralise(t)
            if done:
                p.write_text(new)
                neutralised.append({"path": str(p.relative_to(d)), "marks": done})
        fix_mtimes(d)
        out[cond] = {**size(d), "neutralised": neutralised, "leaks": leak_scan(d)}
    out["raw"]["manuscript_excluded"] = manuscript
    out["raw"]["harness_excluded"] = harness
    return out


def build_item(e3_root: Path, project: dict, plant: dict, e3_row: dict, image: Path,
               out_root: Path, seed: int, keep_work: bool = False) -> dict:  # fmt: skip
    """Re-make, plant and export one E3 copy; write its packets and meta."""
    key = project["key"]
    iid = item_id(seed, key, plant["copy_id"])
    work = out_root / "work" / iid
    item_dir = out_root / "items" / iid
    db = f"e4_{iid}"
    meta = {"item_id": iid, "project": key, "copy_id": plant["copy_id"], "fault": plant["fault"],
            "node": plant.get("node"), "descendants": plant.get("descendants") or [],
            "has_locator": plant.get("has_locator"), "detail": plant.get("detail"),
            "verify_mode": project.get("verify_mode") or "strict", "image": str(image),
            "e3": {"rc": (e3_row.get("score") or {}).get("rc"),
                   "detected": (e3_row.get("score") or {}).get("detected"),
                   "localised_slice": (e3_row.get("score") or {}).get("localised_slice")}}  # fmt: skip
    shutil.rmtree(work, ignore_errors=True)
    base = e3_root / key / "base"
    try:
        for d in ("workdir", "home", "work"):
            shutil.copytree(base / d, work / d, symlinks=True)
        (work / "plan").mkdir()
        with _CLONE_LOCK:
            _store.drop_db(db)
            _store.create_db(db, template=base_db(e3_root, key))
        if plant["ops"]:
            write_json(work / "plan" / "plant.json", {"ops": plant["ops"]})
            pl = run_inner(image, e3_root, key, work, db, ["plant", "/plan/plant.json"], "planted")  # fmt: skip
            bad = [o for o in pl.get("ops") or [] if not o.get("ok")]
            if pl.get("error") or bad or len(pl.get("ops") or []) != len(plant["ops"]):
                raise RuntimeError(f"plant failed: {pl.get('error') or (bad[0].get('error') if bad else 'ops missing')}")  # fmt: skip
        rc = ctr(image, work, ["python", "/e4bin/_inner.py", "export", meta["verify_mode"], "/plan/export.json", "/plan/slice"],
                 db, work / "export.log", overlay_ro(e3_root, key), work / "plan",
                 extra_binds=[(E4_INNER, "/e4bin:ro")])  # fmt: skip
        exp_path = work / "plan" / "export.json"
        if not exp_path.is_file():
            raise RuntimeError(f"export rc={rc}; see {work / 'export.log'}")
        exp = read_json(exp_path)
        meta["packets"] = write_packets(item_dir, work / "workdir", exp, work / "plan" / "slice")  # fmt: skip
        meta["clew"] = {
            k: exp[k]
            for k in ("verdict_rc", "failing", "focus", "commands_rc", "review")
        }
        meta["clew"]["slice_sizes"] = {cid: {"runs": len((s or {}).get("runs") or []), "files": len((s or {}).get("files") or [])}
                                       for cid, s in (exp.get("slices") or {}).items()}  # fmt: skip
        meta["reproduces_e3"] = exp["verdict_rc"] == meta["e3"]["rc"]
        meta["candidates"] = candidate_nodes(
            item_dir / "raw" / "project", exp["claims"]
        )
        meta["status"] = "built"
    except Exception as exc:  # stx-allow: fallback (reason: recorded per item as build_failed and counted, never used)
        meta.update(status="build_failed", error=f"{type(exc).__name__}: {exc}"[:800])
    finally:
        _store.drop_db(db)
        if not keep_work:
            shutil.rmtree(work, ignore_errors=True)
    write_json(out_root / "key" / f"{iid}.json", meta)  # the KEY: never inside a packet
    return meta


def candidate_nodes(project_dir: Path, claims: list[dict]) -> list[str]:
    """Every node a reader could name: each claim and each project file (the
    random reader draws from this; also the chance level of localisation)."""
    files = sorted(f"file:{C_PROJECT}/{p.relative_to(project_dir)}" for p in project_dir.rglob("*") if p.is_file())  # fmt: skip
    return sorted(f"claim:{c['claim_id']}" for c in claims) + files
