"""Within-item crossover: who reads which item in which condition, in what order.

Every reader reads every item exactly ONCE, in one condition (``slice`` or
``raw``). Readers come in pairs; within a pair the two readers get
complementary conditions for every item, so with R readers (R even) every
item is read R/2 times in each condition — the item-level contrast is
balanced by construction. Within a reader, conditions alternate over the
items of each fault-class stratum (strata in a seeded order, the parity
carried from one stratum to the next, a seeded coin for the first item),
so each reader has half of every stratum in each condition (±1) and half
of all items (±1). Presentation order is shuffled per reader.

Everything is seeded: ``random.Random(f"{seed}|pair|{p}")`` for pair p's
assignment, ``random.Random(f"{seed}|order|{r}")`` for reader r's order.
"""

from __future__ import annotations

import hashlib
import random

CONDITIONS = ("slice", "raw")


def unit_id(seed: int, reader: str, item: str, cond: str) -> str:
    return (
        "u" + hashlib.sha256(f"{seed}|{reader}|{item}|{cond}".encode()).hexdigest()[:12]
    )


def assign(items: list[dict], n_readers: int, seed: int) -> list[dict]:
    """Units ``{"unit_id", "reader_id", "item_id", "condition", "stratum",
    "position"}`` for ``items`` (``{"item_id", "stratum"}``)."""
    if n_readers < 2 or n_readers % 2:
        raise ValueError(
            "n_readers must be an even number >= 2 (readers come in pairs)"
        )
    ids = [i["item_id"] for i in items]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate item ids")
    strata: dict[str, list[str]] = {}
    for it in sorted(items, key=lambda i: i["item_id"]):
        strata.setdefault(it["stratum"], []).append(it["item_id"])
    stratum_of = {i["item_id"]: i["stratum"] for i in items}
    per_reader: dict[str, list[tuple[str, str]]] = {}
    for p in range(n_readers // 2):
        rng = random.Random(f"{seed}|pair|{p}")
        parity = rng.randrange(2)
        order = sorted(strata)
        rng.shuffle(order)
        a, b = f"r{2 * p:02d}", f"r{2 * p + 1:02d}"
        per_reader[a], per_reader[b] = [], []
        for s in order:
            its = list(strata[s])
            rng.shuffle(its)
            for it in its:
                per_reader[a].append((it, CONDITIONS[parity]))
                per_reader[b].append((it, CONDITIONS[1 - parity]))
                parity = 1 - parity
    units = []
    for r, pairs in sorted(per_reader.items()):
        rng = random.Random(f"{seed}|order|{r}")
        pairs = sorted(pairs)
        rng.shuffle(pairs)
        for pos, (it, cond) in enumerate(pairs):
            units.append({"unit_id": unit_id(seed, r, it, cond), "reader_id": r, "item_id": it,
                          "condition": cond, "stratum": stratum_of[it], "position": pos})  # fmt: skip
    return units


def balance(units: list[dict]) -> dict:
    """The design's balance, measured from the units themselves."""
    readers = sorted({u["reader_id"] for u in units})
    items = sorted({u["item_id"] for u in units})
    per_item = {i: {c: sum(1 for u in units if u["item_id"] == i and u["condition"] == c) for c in CONDITIONS} for i in items}  # fmt: skip
    once = all(sum(1 for u in units if u["reader_id"] == r and u["item_id"] == i) == 1 for r in readers for i in items)  # fmt: skip
    gap_total = max(abs(sum(1 for u in units if u["reader_id"] == r and u["condition"] == "slice")
                        - sum(1 for u in units if u["reader_id"] == r and u["condition"] == "raw")) for r in readers)  # fmt: skip
    strata = sorted({u["stratum"] for u in units})
    gap_stratum = max(abs(sum(1 for u in units if u["reader_id"] == r and u["stratum"] == s and u["condition"] == "slice")
                          - sum(1 for u in units if u["reader_id"] == r and u["stratum"] == s and u["condition"] == "raw"))
                      for r in readers for s in strata)  # fmt: skip
    return {"readers": len(readers), "items": len(items), "units": len(units),
            "each_reader_reads_each_item_once": once,
            "item_condition_counts_equal": all(v["slice"] == v["raw"] for v in per_item.values()),
            "max_reader_condition_gap": gap_total, "max_reader_stratum_condition_gap": gap_stratum}  # fmt: skip
