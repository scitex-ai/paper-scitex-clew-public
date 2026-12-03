#!/opt/venv-agent/bin/python
"""Out-of-band verifier for SAC capsule runs.

This is a HOST-SIDE process. It runs OUTSIDE the agent's container and
freely reads the oracle from ``$SCITEX_ORACLES_ROOT/<cohort_slug>/``.
The agent capsule never sees it — scoring happens after the agent
exits, and the agent is never told whether it passed. The CONSTRAINTS
that enforce that property live in the agent prompt
(``scripts/cohorts/_shared/prompt.tmpl``); this scorer is
launcher-agnostic.

This file is a thin orchestrator: the actual implementation lives in
the sibling ``_*.py`` modules. The split happened on 2026-05-24 to
bring the file under the project's 512-line ceiling. The public API
re-exported below is what ``tests/scripts/cohorts/_shared/verify/test_verify.py``
reaches in for, plus the operator-facing ``main()`` CLI entry.

stdlib + PyYAML only (no numpy/scipy). The 95% PI for cohort-A
numeric questions is computed from a Student's-t critical value lookup
table for small n; for n with no entry we fall back to a ±5 % relative
tolerance and flag it on the per-question record.

CLI
---
    python scripts/cohorts/_shared/verify/verify.py --cohort A
    python scripts/cohorts/_shared/verify/verify.py --cohort B --capsule bix-10
    python scripts/cohorts/_shared/verify/verify.py --cohort C --runs-root /tmp/runs/cohort_c

See ``docs/CLAIMS_CONTRACT.md`` for the exact JSON shape the agent
must produce at ``/workdir/submission/submission.json`` for the verifier
to score it; ``--validate-only`` runs the pure shape check.

Mount-safety
------------
The verifier REFUSES to write anywhere under any cohort's
``data/cohort_<x>_*/src/benchmark/`` (= the agent-visible mount). Out
paths are restricted to ``runs/...`` and any ``--out-dir`` the
operator passes that clears the ``_assert_safe_out_path`` guard.

Pending scopes (deferred to a follow-up PR)
-------------------------------------------
- Cohort B ``llm_verifier`` questions (~83 of 205) — needs an LLM
  scorer to judge free-form answers. Marked PENDING; the per-question
  record carries enough context (ideal, agent answer, eval_mode) that
  a follow-up scorer can backfill in-place.
- Cohort C ``answer_rubric`` — same story. Free-text rubric needs LLM
  interpretation. Marked PENDING; per-question record carries the
  rubric + agent answer.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure the dir containing this file is on sys.path so the _*.py
# siblings can be imported by absolute name even when this file is
# loaded directly — e.g. by tests via
# ``importlib.util.spec_from_file_location`` or by
# ``python scripts/cohorts/_shared/verify/verify.py``.
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

# ---- Public re-exports -------------------------------------------------
# What the test suite reaches in for via
# ``importlib.util.spec_from_file_location("verify_under_test", VERIFY_PY)``.
# Listed explicitly so consumers see one stable surface even though the
# implementation lives in many small modules.

from _constants import (  # noqa: F401
    COHORT_SLUGS,
    _FORBIDDEN_OUT_SUBSTRINGS,
    STATUS_PASS,
    STATUS_FAIL,
    STATUS_PENDING,
    STATUS_MALFORMED,
    CAPSULE_NO_RUN,
    CAPSULE_NO_ORACLE,
    CAPSULE_ALL_PASS,
    CAPSULE_PARTIAL,
    CAPSULE_FAIL,
    CAPSULE_PENDING,
    CAPSULE_MALFORMED,
    SHAPE_OK,
    SHAPE_MISSING,
    SHAPE_UNREADABLE,
    SHAPE_NOT_OBJECT,
    SHAPE_NO_CLAIMS,
    SHAPE_CLAIMS_NOT_LIST,
    SHAPE_CLAIM_NOT_OBJECT,
    SHAPE_CLAIM_MISSING_FIELD,
    SHAPE_CLAIM_NONSTRING_FIELD,
)
from _paths import _default_runs_root, _oracle_root, _repo_root  # noqa: F401
from _safety import MountSafetyError, _assert_safe_out_path  # noqa: F401
from _results import CapsuleResult, QResult  # noqa: F401
from _numeric import _normalize_numeric_string, _to_float  # noqa: F401
from _claims import (  # noqa: F401
    _extract_claims_list,
    _find_answer_for_key,
    _load_claims_json,
)
from _score_a import (  # noqa: F401
    _ABSTAIN_ANSWER_TEXT,
    _ABSTAIN_REASON_PREFIX,
    _find_claim_for_key,
    _is_agent_abstention,
    _load_cohort_a_oracle,
    _score_a_list,
    _score_a_numeric,
    _score_a_string,
    _t_crit_95,
    score_cohort_a,
)
from _score_b import (  # noqa: F401
    _load_cohort_b_oracle,
    _natural_sort_key,
    _score_b_range,
    _score_b_str,
    score_cohort_b,
)
from _score_c import (  # noqa: F401
    _cohort_c_ordinal_map,
    _load_cohort_c_oracle,
    score_cohort_c,
)
from _runner import (  # noqa: F401
    _capsule_claims_path,
    _discover_capsule_ids,
    _run_cohort,
    write_summary,
)
from _shape import (  # noqa: F401
    _validate_claim_entry,
    run_validate_only,
    validate_shape,
    write_shape_summary,
)
from _upstream import try_load_upstream_evaluations  # noqa: F401
from _cli import _build_argparser, main  # noqa: F401


if __name__ == "__main__":
    raise SystemExit(main())

# EOF
