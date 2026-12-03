"""Scoring data model — QResult + CapsuleResult dataclasses.

Used by every per-cohort scorer and by the summary aggregator. The
``finalize()`` method on CapsuleResult walks the per-question status mix
and resolves the capsule-level CAPSULE_* status.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

from _constants import (
    STATUS_PASS,
    STATUS_FAIL,
    STATUS_PENDING,
    CAPSULE_NO_RUN,
    CAPSULE_NO_ORACLE,
    CAPSULE_ALL_PASS,
    CAPSULE_PARTIAL,
    CAPSULE_FAIL,
    CAPSULE_PENDING,
    CAPSULE_MALFORMED,
)


@dataclass
class QResult:
    question: str
    status: str
    expected: Any = None
    got: Any = None
    note: str = ""

    def asdict(self) -> dict:
        return asdict(self)


@dataclass
class CapsuleResult:
    capsule_id: str
    status: str
    n_pass: int = 0
    n_fail: int = 0
    n_pending: int = 0
    n_malformed: int = 0
    per_question: list[QResult] = field(default_factory=list)
    note: str = ""

    def add(self, q: QResult) -> None:
        self.per_question.append(q)
        if q.status == STATUS_PASS:
            self.n_pass += 1
        elif q.status == STATUS_FAIL:
            self.n_fail += 1
        elif q.status == STATUS_PENDING:
            self.n_pending += 1
        else:
            self.n_malformed += 1

    def finalize(self) -> None:
        if self.status in (CAPSULE_NO_RUN, CAPSULE_NO_ORACLE):
            return
        if self.n_pass and not (self.n_fail or self.n_pending or self.n_malformed):
            self.status = CAPSULE_ALL_PASS
        elif self.n_pass and (self.n_fail or self.n_pending or self.n_malformed):
            self.status = CAPSULE_PARTIAL
        elif self.n_fail and not self.n_pass:
            self.status = CAPSULE_FAIL
        elif self.n_pending and not (self.n_pass or self.n_fail or self.n_malformed):
            self.status = CAPSULE_PENDING
        elif self.n_malformed and not (self.n_pass or self.n_fail or self.n_pending):
            self.status = CAPSULE_MALFORMED
        else:
            self.status = CAPSULE_PARTIAL

    def asdict(self) -> dict:
        d = asdict(self)
        d["per_question"] = [q.asdict() for q in self.per_question]
        return d
