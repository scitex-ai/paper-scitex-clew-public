"""Everything after the claims are minted: report, gate, whitelist, render.

ORDERING IS THE POINT and is preserved exactly. The evidence gate used to run
at the very END of main(), i.e. AFTER sw.claim.render() had already regenerated
claims_rendered.tex -- the file the PDF actually reads. So the run published the
bad numbers into the manuscript and THEN exited 1 about them. A gate that fires
after it has already published is not preventing anything; it is annotating
damage. It runs before the whitelist write and before the render, so a red run
leaves the manuscript artifacts untouched.
"""

import json
import os

# Curated list of claims that a reader should be able to hover on in the
# live-paper viewer (scitex-cloud#133). Keep narrow: abstract-level or
# Results-level headline numbers. Intermediate stats still tracked as
# \vclaim but without a hover badge. See issue #22 for rationale.
HOVER_WHITELIST = {
    # Tamper detection (abstract + highlights)
    "tamper_total_trials",
    "tamper_accuracy",
    # Session overhead (abstract)
    "session_overhead_s_median",
    # FigRecipe (abstract)
    "figrecipe_n_styles",
    # Merkle-root grouper (abstract + highlights)
    "grouper_compression",
    "grouper_n_files",
    "grouper_n_nodes",
    # Package inventory (Results §3.0, headline ecosystem scale)
    "n_format_exts",
    "n_both_formats",
    "n_linter_rules",
    "n_linter_categories",
    # MCP ecosystem (Results §3.0)
    "n_mcp_tools",
    "n_workflow_stages",
    # Clew levels (abstract, methods)
    "n_verification_levels",
    # Reference integrity (abstract + highlights + Results §3.5)
    "refs_total",
    "refs_verified",
    "refs_contradicted",
    "refs_unverifiable",
    "crossref_n_records",
    # Cohort-A matched-intersection rates (abstract)
    "cohorta_inter_allq_rate",
    "cohorta_inter_textq_rate",
    "cohorta_inter_figq_rate",
}

_OLD_VCLAIM_DEF = (
    "\\@ifundefined{vclaim}{%\n"
    "  \\newcommand{\\vclaim}[2][nature]{%\n"
    "    \\@ifundefined{v@claim@#2@#1}{[\\texttt{claim:#2}]}{%\n"
    "      \\csname v@claim@#2@#1\\endcsname}%\n"
    "  }%\n"
    "}{}"
)

_NEW_VCLAIM_DEF = (
    "%% Note: #-tokens doubled to ## because this file is inlined inside\n"
    "%% \\IfFileExists{...}{BODY}{} at compile time (see paper issue #17).\n"
    "\\providecommand{\\vclaim}[2][nature]{%\n"
    "  \\expandafter\\ifx\\csname v@claim@##2@##1\\endcsname\\relax\n"
    "    [\\texttt{claim:##2}]%\n"
    "  \\else\n"
    "    \\csname v@claim@##2@##1\\endcsname%\n"
    "  \\fi}"
)


def print_provenance_report(registrar):
    """Print the chain state FIRST, so a red run still tells you what linked.

    It used to sit after the render, which meant the gate's exit would have
    suppressed it once the gate moved up.
    """
    linked, unlinked = registrar.linked, registrar.unlinked
    print("=" * 60)
    print(f"PROVENANCE: {len(linked)} claim(s) linked to a producing clew session")
    print(f"PROVENANCE: {len(unlinked)} claim(s) with NO producing session")
    if unlinked:
        print("\n  UNLINKED claims (output_hash only -- NOT a verifiable chain):")
        by_output = {}
        for claim_id, out in unlinked.items():
            by_output.setdefault(out, []).append(claim_id)
        for out, ids in sorted(by_output.items()):
            producer = registrar.producers.get(out)
            print(f"    {out}")
            print(
                f"        producer: {producer or 'NONE DECLARED (no producing script)'}"
            )
            print(f"        {len(ids)}: {', '.join(sorted(ids))}")
        print(
            "\n  These outputs have no run recorded in clew. Re-run the producing\n"
            "  experiment under @stx.session (and save via stx.io, not raw json)\n"
            "  so the run->file edge exists, then re-run this script."
        )
    print("=" * 60)


def load_claims(ctx):
    """Read claims.json ONCE. One read, one source of truth."""
    with open(ctx.claims_json) as f:  # stx-allow: STX-IO006
        return json.load(f)  # stx-allow: STX-IO006


def retire_claims(ctx, writer, claims_data, claim_ids, archive_path):
    """Retire ``claim_ids`` through scitex-writer, archiving each one first.

    scitex-writer >= 2.44 keeps its claims IN the clew store and derives
    claims.json from it, so a claim is retired with ``writer.claim.remove``
    (clew ``supersede_claim``: the row stays in the store as ``superseded``,
    and the derived export is refreshed). Deleting the key from claims.json
    would leave the store row live, and the next compile would export it back.

    Before anything is retired, every record is written to ``archive_path``:
    the claims.json entry and the clew store row, so nothing is lost. Any
    refusal from writer stops the run (the archive already holds the full set).
    Returns the sorted retired ids.
    """
    import dataclasses

    from scitex_clew import list_claims

    ids = sorted(claim_ids)
    registered = claims_data.get("claims", {})
    rows = {
        row.claim_id: dataclasses.asdict(row)
        for row in list_claims(limit=1_000_000, include_superseded=True)
        if row.claim_id in set(ids)
    }
    archive = {
        "n_retired": len(ids),
        "claims": {
            cid: {"claims_json": registered.get(cid), "clew_store": rows.get(cid)}
            for cid in ids
        },
    }
    # Plain json, like every other write here: the registrar must not record
    # its own writes as runs in the store whose claims it is changing.
    text = json.dumps(archive, indent=2, default=str)  # stx-allow: STX-IO006
    with open(archive_path, "w") as f:  # stx-allow: STX-IO006
        f.write(text + "\n")
    print(f"  archived {len(ids)} claim record(s) -> {archive_path}")

    for cid in ids:
        result = writer.claim.remove(project_dir=ctx.paper, claim_id=cid)
        if not (isinstance(result, dict) and result.get("success")):
            raise RuntimeError(f"writer refused to retire {cid!r}: {result}")
        registered.pop(cid, None)
    print(f"  RETIRED {len(ids)} claim(s); {len(registered)} remain.")
    return ids


def declared_claim_ids(experiments):
    """Every claim id the spec table declares."""
    return {c.claim_id for spec in experiments for c in spec.claims}


def orphan_pass(
    ctx, claims_data, registrar, prune=False, writer=None, archive_path=None
):
    """Name claims whose producer is gone. Prune only when explicitly armed.

    claims.json is APPEND-ONLY in practice: the registrar is "idempotent:
    replaces in place" but has never REMOVED a claim whose producing experiment
    stopped emitting it. So a claim outlives its own source and keeps rendering
    a cached value forever. Two live proofs: cohort_scope, which the registrar
    SKIPs for lack of a summary.json while its 4 claims still render; and the
    nine cohort_a_v0_pilot rows retired from the script in PR #213 whose rows
    remain.

    AN ORPHAN IS A CLAIM THIS RUN DID NOT REGISTER. The registrar has just
    walked every producer it knows about, so anything untouched has no producer
    here any more. That is the honest definition and it is only as good as this
    script's coverage -- a claim registered by some OTHER route looks identical
    to an orphan from in here.

    REPORT-ONLY BY DEFAULT for exactly that reason. Deleting rows from the
    manuscript's claim corpus is a bulk destructive operation, so it names the
    affected set and exits; pruning is a deliberate act behind
    CLAIMS_PRUNE_ORPHANS=1, and it archives then retires through writer
    (``retire_claims``). Returns the sorted orphan ids.
    """
    registered = claims_data.get("claims", {})
    seen = set(registrar.linked) | set(registrar.unlinked)
    orphans = sorted(set(registered) - seen)
    if not orphans:
        print(f"ORPHANS: none ({len(registered)} claim(s), all registered by this run)")
        return orphans

    print()
    print("=" * 60)
    print(
        f"ORPHANS: {len(orphans)}/{len(registered)} claim(s) in claims.json that "
        f"THIS RUN did not register"
    )
    by_source = {}
    for cid in orphans:
        by_source.setdefault(
            registered[cid].get("output_file") or "<no output_file set>", []
        ).append(cid)
    for src, ids in sorted(by_source.items()):
        print(f"    {src}")
        print(f"        {len(ids)}: {', '.join(sorted(ids))}")

    if not prune:
        print(
            "\n  REPORT ONLY -- nothing removed. These have no producer in this\n"
            "  script any more, so they keep rendering a cached value that nothing\n"
            "  can regenerate. Re-arm the producing experiment, or prune with\n"
            "  CLAIMS_PRUNE_ORPHANS=1 once you have read the list above.\n"
            "  A claim registered by some other route would look identical to an\n"
            "  orphan from in here, which is why this does not prune by default."
        )
        print("=" * 60)
        return orphans

    if writer is None or not archive_path:
        raise SystemExit(
            "CLAIMS_PRUNE_ORPHANS=1 needs CLAIMS_RETIRED_ARCHIVE=<path>: every "
            "pruned claim is archived before it is retired"
        )
    retire_claims(ctx, writer, claims_data, orphans, archive_path)
    print("=" * 60)
    return orphans


def evidence_gate(ctx, registered):
    """Report claims whose output_file is gone. Returns True if all present.

    A claim whose output_file is gone cannot be verified by ANYTHING -- not by
    re-hashing it, not by walking its chain. Such a claim nonetheless kept
    rendering a confident cached value into the manuscript, and kept reporting
    has_provenance=True, because that flag only asks whether the field is SET,
    never whether the file EXISTS.
    """
    missing = {}
    for claim_id, entry in registered.items():
        out = entry.get("output_file")
        if not out:
            missing.setdefault("<no output_file set>", []).append(claim_id)
            continue
        resolved = out if os.path.isabs(out) else os.path.join(ctx.project_root, out)
        if not os.path.isfile(resolved):
            missing.setdefault(out, []).append(claim_id)

    if not missing:
        return True

    n_missing = sum(len(ids) for ids in missing.values())
    print()
    print("=" * 60)
    print(
        f"EVIDENCE MISSING: {n_missing}/{len(registered)} claim(s) cite an "
        f"output file that DOES NOT EXIST"
    )
    for out, ids in sorted(missing.items()):
        print(f"    {out}")
        print(f"        {len(ids)}: {', '.join(sorted(ids))}")
    print(
        "\n  Each of these still renders a cached value into the manuscript while\n"
        "  the evidence behind it is gone. Regenerate the producing experiment, or\n"
        "  retire the claim and rewrite the sentence that cites it.\n"
        "  Do NOT silence this check to make the claims pane green."
    )
    print(
        "\n  NOT RENDERED. claims.json has been updated by this run, but the\n"
        "  whitelist annotation and claims_rendered.tex were skipped, so the\n"
        "  manuscript still holds its previous render. That is deliberate --\n"
        "  the two are now out of step, and re-rendering is what would put the\n"
        "  unbacked numbers into the PDF. Fix the evidence, then re-run."
    )
    print("=" * 60)
    return False


def annotate_whitelist(ctx, claims_data):
    """Mark which claims get a hover badge, and write claims.json back.

    claims_data was loaded by the evidence gate -- deliberately not re-read
    here. One read, one source of truth: a second load could observe a
    different file than the gate just cleared.
    """
    for cid, entry in claims_data.get("claims", {}).items():
        entry["whitelist"] = cid in HOVER_WHITELIST
    with open(ctx.claims_json, "w") as f:  # stx-allow: STX-IO006
        json.dump(claims_data, f, indent=2, ensure_ascii=False)  # stx-allow: STX-IO006
        f.write("\n")
    hover_count = sum(
        1 for e in claims_data.get("claims", {}).values() if e.get("whitelist")
    )
    print(
        f"  Whitelisted for hover UI: {hover_count}/{len(claims_data.get('claims', {}))}"
    )


def render(ctx, writer):
    """Render claims to LaTeX, then patch a legacy \\vclaim definition if present.

    Upstream scitex-writer now emits the portable (\\providecommand + ##) form
    directly (paper issue #17 fixed). The post-processing below remains only as
    belt-and-suspenders for environments pinned to an older scitex-writer: if
    the outdated pattern is present it gets rewritten; if the upstream fix is
    already in place this block is a no-op.
    """
    print()
    print("Rendering claims to LaTeX...")
    writer.claim.render(project_dir=ctx.paper)
    print("Rendered → paper/00_shared/claims_rendered.tex")

    with open(ctx.claims_rendered) as f:
        src = f.read()
    if _OLD_VCLAIM_DEF in src:
        src = src.replace(_OLD_VCLAIM_DEF, _NEW_VCLAIM_DEF)
        with open(ctx.claims_rendered, "w") as f:
            f.write(src)
        print("Patched legacy \\vclaim definition (upstream scitex-writer is older)")

    total = writer.claim.list(project_dir=ctx.paper)
    n = total.get("count") if isinstance(total, dict) else (len(total) if total else 0)
    print(f"\nTotal claims in claims.json: {n}")


# EOF
