"""Evidence loaders used by the spec tables (_specs_*.py).

Split out of _specs.py (2026-11-25) so the claim table stays a table: the
functions here are what the table's entries call, not claims themselves.
The path resolvers and value helpers of the pre-rewrite specs went with
those specs (retired 2026-11-25; see _specs.py).
"""

import csv

from ._spec_types import ClaimSpec


def at(summary, pointer):
    """The node of ``summary`` at an RFC 6901 JSON Pointer (``/a/b/0``).

    The same pointer goes into the claim's ``source_keys``, so the value the
    registrar mints and the value ``clew verify`` re-reads come from one
    location. No key here contains ``/`` or ``~``, so no escaping is needed.
    """
    node = summary
    for part in pointer.split("/")[1:]:
        node = node[int(part)] if isinstance(node, list) else node[part]
    return node


def scalar(claim_id, claim_type, pointer, fmt, context):
    """A claim whose whole value is the number or string at ``pointer``.

    ``fmt`` (a ``str.format`` pattern) sets how many digits the manuscript
    states; ``clew verify`` compares the located source value within the
    precision the claim is written with (``"0.92"`` -> +-0.005).
    """
    return ClaimSpec(
        claim_id,
        claim_type,
        lambda s: fmt.format(at(s, pointer)),
        context,
        source_keys={".": {"pointer": pointer}},
    )


def ratio(claim_id, num_pointer, den_pointer, context):
    """An ``n/N`` claim: both counts located, rendered ``{n}/{N}``.

    Writer type ``value``: only a value claim renders a dict through its
    ``template`` (a ``statistic`` dict renders as the dict's repr)."""
    return ClaimSpec(
        claim_id,
        "value",
        lambda s: {
            "n": at(s, num_pointer),
            "N": at(s, den_pointer),
            "template": "{n}/{N}",
        },
        context,
        source_keys={"n": {"pointer": num_pointer}, "N": {"pointer": den_pointer}},
    )


def rendered(value):
    """The text writer prints for a minted value: a dict through its
    ``template`` (``str.format(**value)``), anything else as ``str``."""
    if isinstance(value, dict):
        return value["template"].format(**value)
    return str(value)


def read_csv_rows(path):
    """Every row of an evidence CSV, as dicts of strings: the registrar's one CSV reader.

    Plain ``csv`` rather than stx.io for the same reason read_summary uses
    plain ``json``: the registrar runs outside any session, and stx.io's
    load hook would still open the clew store (the host's default store
    when ``SCITEX_STORE_DSN`` is unset, e.g. under the unit tests).
    """
    with open(path, newline="") as f:  # stx-allow: STX-IO006
        return list(csv.DictReader(f))


def load_keyed_csv(key):
    """Loader callable: an evidence CSV as ``{row[key]: row}``."""

    def load(path):
        return {row[key]: row for row in read_csv_rows(path)}

    return load


# EOF
