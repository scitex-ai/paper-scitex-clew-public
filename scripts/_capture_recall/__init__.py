"""E1 instrument: Clew capture recall/precision against an strace ground truth.

``trace_run`` -> ``parse_strace`` gives the OS truth set, ``clew_records``
gives what Clew recorded, ``compare`` scores one against the other. The CLI
(``python -m scripts._capture_recall``) chains them and writes JSON + markdown.
See ``docs/study-plans/e1-capture-recall.md``.

This package is library code, not an experiment session: it never calls
``@stx.session`` and never writes to the store it measures.
"""

from ._clew import clew_records, list_session_ids, project_scope
from ._compare import compare, to_markdown
from ._pathmap import map_path, parse_path_map
from ._strace import (
    DEFAULT_IGNORE,
    ROOT_UNIT,
    TRACED_SYSCALLS,
    parse_strace,
    parse_strace_detailed,
    trace_run,
)

__all__ = [
    "DEFAULT_IGNORE",
    "ROOT_UNIT",
    "TRACED_SYSCALLS",
    "clew_records",
    "compare",
    "list_session_ids",
    "map_path",
    "parse_path_map",
    "parse_strace",
    "parse_strace_detailed",
    "project_scope",
    "to_markdown",
    "trace_run",
]
