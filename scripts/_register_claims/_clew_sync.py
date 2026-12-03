"""Mirror manuscript claims into clew's store so `clew verify` can see them."""

import os

from scitex_clew import add_claim, list_claims

#: The metadata schema scitex-writer >= 2.44 stamps on the clew row it
#: registers for each writer claim (writer stores its claims IN clew).
WRITER_SCHEMA_PREFIX = "scitex-writer-claim/"


def writer_owned_ids():
    """Claim ids whose clew row writer registered (``metadata.schema``).

    Under scitex-writer >= 2.44 ``sw.claim.add`` IS the clew registration:
    the row carries the claim's value, its ``source_keys`` locator, its
    producing session and writer's metadata. Overwriting it with a bare
    ``add_claim`` (no locator, no writer metadata) would drop the locator and
    make writer treat the row as foreign on its next sync, so such rows are
    never re-written here.
    """
    owned = set()
    for claim in list_claims(limit=100_000):
        schema = (claim.metadata or {}).get("schema", "")
        if str(schema).startswith(WRITER_SCHEMA_PREFIX):
            owned.add(claim.claim_id)
    return owned


def register_into_clew(ctx, registered, mode):
    """Mirror every manuscript claim into clew's store.

    THE GAP THIS CLOSES. The manuscript's claims live only in scitex-writer's
    claims.json. They were never registered into clew, so `clew verify` -- and
    therefore the compile-time provenance gate -- has been checking a claim set
    DISJOINT from the manuscript. Measured coverage before this: 1 claim in the
    canonical clew store, and it is a cohort-A capsule's benchmark answer, not
    one of ours. Coverage of the paper's claims was 0 of 49.

    EXPECT THIS TO MAKE THINGS LOOK WORSE, because they already are. Once these
    are registered, clew will report the claims whose output_file no longer
    exists as `missing`, and the ones with no producing session as unchained.
    That red IS the paper's honest state. Do not point claims at convenient
    surviving artifacts, and do not retire inconvenient ones, to close the gap:
    green has to be earned by regenerating evidence.

    WRITER-OWNED ROWS ARE LEFT ALONE. Since scitex-writer 2.44 the registrar's
    ``sw.claim.add`` already writes each claim into clew, with its locator.
    A claim whose clew row writer owns is reported ``IN-CLEW (writer)`` and
    never re-written (see :func:`writer_owned_ids`); only a claim clew does
    not hold from writer is added, with its ``source_keys``.

    DRY-RUN BY DEFAULT. Writing rows into the shared clew store is a bulk
    operation, so it prints the plan and writes nothing unless explicitly armed
    with CLEW_REGISTER_MODE=write. Read the plan before arming it.

    Returns (n_planned, n_written).
    """
    print()
    print("=" * 60)
    print(f"CLEW REGISTRATION [{mode}]: {len(registered)} manuscript claim(s)")

    owned = writer_owned_ids()
    n_written = 0
    n_no_evidence = 0
    n_no_session = 0
    n_owned = 0
    for claim_id, entry in sorted(registered.items()):
        source_file = entry.get("output_file")
        # Resolve to absolute: clew keys its DB on ABSOLUTE paths, and a
        # relative source_file silently resolves to nothing later.
        if source_file and not os.path.isabs(source_file):
            source_file = os.path.join(ctx.project_root, source_file)

        # Print the AFFECTED SET, not a count to be taken on trust. The two
        # flags are the edges worth spot-checking: NO-EVIDENCE means clew will
        # report this claim `missing` the moment it is registered, and
        # NO-SESSION means it can only ever be a file-integrity check, never a
        # chain. Both are expected on today's corpus and both are the point.
        has_evidence = bool(source_file) and os.path.isfile(source_file)
        has_session = bool(entry.get("session_id"))
        in_clew = claim_id in owned
        n_no_evidence += not has_evidence
        n_no_session += not has_session
        n_owned += in_clew
        flags = "".join(
            [
                "" if has_evidence else " NO-EVIDENCE",
                "" if has_session else " NO-SESSION",
                "" if entry.get("source_keys") else " NO-LOCATOR",
                " IN-CLEW (writer)" if in_clew else "",
            ]
        )
        print(f"    {claim_id:<34}{flags}")

        if mode != "write" or in_clew:
            continue
        add_claim(
            file_path=ctx.claims_rendered,
            claim_type=entry.get("type", "value"),
            claim_value=entry.get("value"),
            source_file=source_file,
            source_session=entry.get("session_id"),
            claim_id=claim_id,
            source_keys=entry.get("source_keys"),
        )
        n_written += 1

    print(
        f"  of {len(registered)}: {n_no_evidence} with NO EVIDENCE ON DISK, "
        f"{n_no_session} with NO PRODUCING SESSION, {n_owned} already in clew "
        "from writer (never re-written)"
    )
    if mode == "write":
        print(f"  wrote {n_written} claim(s) into clew")
    else:
        print(
            "  DRY RUN -- nothing written. Re-run with CLEW_REGISTER_MODE=write\n"
            "  to arm. The plan is one clew claim per manuscript claim that writer\n"
            "  has not already stored in clew, keyed by the writer-side claim_id so\n"
            "  re-registration replaces rather than duplicates, with source_file\n"
            "  made absolute, its source_keys carried over, and source_session\n"
            "  carried through as-is (None stays None -- we do not invent links)."
        )
    print("=" * 60)
    return len(registered), n_written


# EOF
