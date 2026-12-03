"""Capsule-structure validator for the SAC v3 spec emitter.

Added 2026-06-10 (fix/capsule-isolation-harness) after the audit on
the operator_inspect_demo run (capsule-0220918) confirmed that the
host-process pilot_haiku/runner.py had bound the entire capsule —
including the `results/` ground-truth artefacts and the
`code/dump/log_evaluate.txt` answer copy — into the agent's
read-write context. The agent then directly read those answers
(transcript.jsonl L19/L63) instead of recomputing them, producing a
trivially-cheating "submission".

This validator is the structural backstop that refuses to emit a
spec.yaml when the proposed `/input` bind source contains a
`results/` directory (the standard CORE-Bench reference-outputs
directory), or when the PROMPT.md or any declared bind references a
host absolute path or the ground-truth `results` tree
(`/input/results` or `/results/`). It runs *in addition to*
`_guard.assert_safe_bind*` (which is the oracle-substring guard).

Note (2026-07-04): the prompt-side check refuses only the ground-
truth `results` references above — NOT a bare, /workdir-relative
`results/`, which the scitex solver legitimately uses for its own
`<script>_out/results/` output. See `_FORBIDDEN_PROMPT_SUBSTRINGS`.

A single policy knob controls how the "code copies of expected
outputs" case (e.g. `code/dump/log_evaluate.txt`) is treated:

    CLEW_CAPSULE_CODE_INTERNAL_COPIES_POLICY=leak    (default — strict)
    CLEW_CAPSULE_CODE_INTERNAL_COPIES_POLICY=allow   (treat as legitimate)

Under "leak" (the lead's default-strict per the audit), the
validator refuses to emit when a capsule's `code/dump/`,
`code/cache/`, or `code/_internal/` directory contains a
`log_evaluate.txt` / `log_predict.txt` / `_evaluate*` / `_predict*`
file that looks like a verbatim copy of the eval pipeline's output.

Under "allow", those code-internal copies are treated as part of
the legitimate input the agent may consult — operator's Q2 may
decide this is appropriate (some capsules pre-stage reference
metrics for re-derivation rather than for answer-lift). The flip
point is exactly this knob; the rest of the harness is unchanged.
"""

from __future__ import annotations

import os
import re
from pathlib import Path


__all__ = [
    "CapsuleStructureError",
    "assert_capsule_structure",
    "assert_prompt_no_host_paths",
    "POLICY_LEAK",
    "POLICY_ALLOW",
    "policy_from_env",
]


POLICY_LEAK = "leak"
POLICY_ALLOW = "allow"
_POLICY_ENV = "CLEW_CAPSULE_CODE_INTERNAL_COPIES_POLICY"

# Filenames whose presence under <capsule>/code/{dump,cache,_internal}/
# is treated as a structural cheat-path under the strict "leak" policy.
# Mirror the CORE-Bench eval-pipeline output names (see operator's
# inspect_capsule helper + the bad-run transcript at line 19).
_CODE_COPY_NAMES = (
    "log_evaluate.txt",
    "log_predict.txt",
    # ``pred_label.txt`` — per-sample (predicted, ground-truth) class
    # ID pairs from the CORE-Bench eval pipeline. Added 2026-06-11
    # after jobid 26002134 (capsule-0220918) self-admitted it could
    # have used this file to answer the "report eval accuracy"
    # question by summing ``pred==gt`` without ever running
    # evaluate.py. log_evaluate.txt is the eval STDOUT (top-line
    # leak); pred_label.txt is the precursor data that allows the
    # same accuracy/loss to be recomputed offline. Both are
    # answer-equivalent under the strict ``leak`` policy.
    "pred_label.txt",
)
_CODE_COPY_PREFIXES = (
    "_evaluate",
    "_predict",
)
_CODE_COPY_DIRS = ("dump", "cache", "_internal")


class CapsuleStructureError(RuntimeError):
    """Raised when the capsule bind layout would leak answers to the agent."""


def policy_from_env(env: dict[str, str] | None = None) -> str:
    """Read the active policy from env. Defaults to ``leak`` (strict)."""
    src = env if env is not None else os.environ
    val = (src.get(_POLICY_ENV) or POLICY_LEAK).strip().lower()
    if val not in (POLICY_LEAK, POLICY_ALLOW):
        raise CapsuleStructureError(
            f"invalid {_POLICY_ENV}={val!r}; expected "
            f"{POLICY_LEAK!r} or {POLICY_ALLOW!r}."
        )
    return val


def _scan_results_dir(capsule_dir: Path) -> list[Path]:
    """Return any `results/` directory at the capsule's top level."""
    if not capsule_dir.exists():
        return []
    hits: list[Path] = []
    rd = capsule_dir / "results"
    if rd.exists() and rd.is_dir():
        hits.append(rd)
    return hits


def _scan_code_internal_copies(capsule_dir: Path) -> list[Path]:
    """Return code/{dump,cache,_internal}/{log_evaluate.txt,...} hits.

    Used by the structural validator under the strict ``leak`` policy.
    """
    if not capsule_dir.exists():
        return []
    code = capsule_dir / "code"
    if not code.exists() or not code.is_dir():
        return []
    hits: list[Path] = []
    for sub in _CODE_COPY_DIRS:
        d = code / sub
        if not d.exists() or not d.is_dir():
            continue
        try:
            for child in d.iterdir():
                if not child.is_file():
                    continue
                name = child.name
                if name in _CODE_COPY_NAMES:
                    hits.append(child)
                    continue
                for pref in _CODE_COPY_PREFIXES:
                    if name.startswith(pref):
                        hits.append(child)
                        break
        except OSError:
            continue
    return hits


def assert_capsule_structure(
    *,
    capsule_dir: Path,
    bind_sources: dict[str, Path | str] | None = None,
    policy: str | None = None,
) -> None:
    """Refuse to proceed if the capsule layout would leak answers.

    Checks:
      1. The capsule directory does NOT contain a top-level
         ``results/`` subdir (the standard CORE-Bench reference
         outputs the agent must NOT see).
      2. No declared bind source resolves into the capsule's
         ``results/`` sibling.
      3. Under the strict ``leak`` policy (default), no
         ``code/{dump,cache,_internal}/`` directory contains
         a log_evaluate.txt / log_predict.txt / _evaluate* /
         _predict* file.

    ``policy`` defaults to ``policy_from_env()`` so the same call
    site honours the env knob; pass an explicit value for tests.
    """
    if policy is None:
        policy = policy_from_env()
    # 1. results/ inside the bound capsule
    res_hits = _scan_results_dir(Path(capsule_dir))
    if res_hits:
        raise CapsuleStructureError(
            f"capsule-structure violation: bind source {capsule_dir!s} "
            f"contains a top-level results/ subdir ({res_hits[0]!s}). "
            "Agents would have OS-level access to the cohort's "
            "reference outputs. Strip results/ from the capsule "
            "before binding it at /input, or rebuild the capsule via "
            "scripts/cohorts/<x>/dataset/build_inventory.py (which "
            "writes capsules_extracted/ without the results/ tree)."
        )
    # 2. bind sources reaching into results/
    if bind_sources:
        cap_res = (Path(capsule_dir) / "results").resolve(strict=False)
        for label, host in bind_sources.items():
            try:
                resolved = Path(str(host)).resolve(strict=False)
            except (OSError, RuntimeError):
                continue
            try:
                resolved.relative_to(cap_res)
            except ValueError:
                continue
            raise CapsuleStructureError(
                f"capsule-structure violation: bind {label!r} source "
                f"{host!s} resolves under the capsule's results/ tree "
                f"({cap_res!s}). Re-target the bind outside results/."
            )
    # 3. code/ copies of the eval pipeline output (strict policy)
    if policy == POLICY_LEAK:
        code_hits = _scan_code_internal_copies(Path(capsule_dir))
        if code_hits:
            rels = ", ".join(
                str(p.relative_to(capsule_dir)) for p in code_hits[:5]
            )
            raise CapsuleStructureError(
                f"capsule-structure violation: bind source {capsule_dir!s} "
                f"contains code-internal copies of eval-pipeline output "
                f"({rels}). Under the strict 'leak' policy these are "
                "treated as answer-lift artefacts the agent must NOT "
                "see. Recover by either:\n"
                "  (a) deleting the offending files from the capsule "
                "before binding it, or\n"
                "  (b) setting CLEW_CAPSULE_CODE_INTERNAL_COPIES_POLICY=allow "
                "if the operator has decided those copies are "
                "legitimate input (per Q2 of the audit)."
            )


# ---------------------------------------------------------------------
# Prompt-side check
# ---------------------------------------------------------------------

# Forbidden literal substrings in the stamped prompt — host-absolute
# path roots that have no business reaching the agent (the stamped
# prompt should only reference virtual mounts /input, /questions,
# /prompts, /workdir, /workdir-example), plus the CORE-Bench ground-
# truth reference-outputs dir under the /input mount.
#
# ``results`` narrowing (2026-07-04, fix/prompt-leak-guard-results):
# a BARE ``results/`` substring is NOT forbidden. The scitex solver
# legitimately writes its OWN output under a ``<script>_out/results/``
# subdir — a /workdir-relative output, not a leak — and the prompt
# template documents that idiom
# (``stx.io.save(result, "results/metrics.json")`` plus the
# ``<script>_out/results/`` save-path note). Forbidding the bare token
# FATAL'd spec-generation for every scitex-arm capsule. What MUST stay
# forbidden is a reference to the ground-truth reference-outputs tree,
# caught by two complementary rules:
#   - ``/input/results`` (plain substring, below) — the reference-
#     outputs dir under the /input mount, the concrete leak vector.
#   - an ABSOLUTE ``/results/`` reference (regex ``_ABSOLUTE_RESULTS_RE``,
#     below) — a ``/results/`` at a path boundary (start / after
#     whitespace / after a quote), i.e. NOT preceded by a path-name
#     character. A plain ``/results/`` substring cannot be used here
#     because it also matches the RELATIVE ``<script>_out/results/``
#     note; the boundary regex excludes that (its ``/`` is preceded by
#     ``t``) while still catching a true absolute ``/results/``.
# Both still catch the real leak while allowing the solver's relative
# ``results/`` output. Defence-in-depth: the upstream
# ``assert_capsule_structure`` check (1) independently refuses any
# capsule whose /input bind carries a top-level ``results/`` ground-
# truth dir, so a real ground-truth tree can never render into
# {{TREE_INPUT}} in the first place.
_FORBIDDEN_PROMPT_SUBSTRINGS: tuple[str, ...] = (
    "/home/",
    "/data/gpfs/",
    "/root/proj/",
    "/input/results",
)

# An absolute ``/results/`` reference: ``/results/`` whose leading ``/``
# sits at a path boundary — start of string, or after whitespace or a
# quote — and is NOT preceded by a path-name char (which would make it a
# relative subdir such as the legitimate ``<script>_out/results/``).
_ABSOLUTE_RESULTS_RE = re.compile(r"(?<![\w.\-])/results/")


def assert_prompt_no_host_paths(
    prompt_text: str,
    *,
    extra_forbidden_substrings: tuple[str, ...] = (),
) -> None:
    """Refuse to emit a prompt that contains host absolute paths or a
    ground-truth ``results`` reference (``/input/results`` or an
    absolute ``/results/``).

    A BARE, /workdir-relative ``results/`` (the scitex solver's own
    ``<script>_out/results/`` output subdir) is allowed — only the
    ground-truth references above are rejected. Used by the spec emitter
    against the stamped PROMPT.md text.
    """
    forbidden = _FORBIDDEN_PROMPT_SUBSTRINGS + tuple(
        extra_forbidden_substrings
    )
    hits: list[str] = []
    for needle in forbidden:
        if needle in prompt_text:
            hits.append(needle)
    if _ABSOLUTE_RESULTS_RE.search(prompt_text):
        hits.append("/results/")
    if hits:
        raise CapsuleStructureError(
            "prompt-content violation: stamped prompt contains "
            f"forbidden substring(s): {hits!r}. The agent's prompt "
            "must reference only the virtual mounts (/input, "
            "/questions, /prompts, /workdir, /workdir-example) and "
            "must not contain host-absolute paths or a ground-truth "
            "``results`` reference (/input/results or an absolute "
            "/results/). Inspect the prompt template and the {{TREE_*}} "
            "renderers — host paths should never appear in the "
            "rendered tree blocks. (A /workdir-relative results/ output "
            "subdir, e.g. results/metrics.json, is allowed.)"
        )

# EOF
