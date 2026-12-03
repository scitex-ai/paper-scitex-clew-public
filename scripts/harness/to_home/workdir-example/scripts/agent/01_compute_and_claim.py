#!/usr/bin/env python3
"""Stage 1 — compute a metric from raw input and ground it in a Clew claim.

This is the ONE idiom the scitex arm exists to teach. The failure mode it
kills: copying a number out of the capsule's README / published eval
table and submitting it as "the answer". That number was never derived
from the raw input on this machine, so it cannot be evidence-bound — a
guess wearing a lab coat.

The correct chain, end to end:

    input/predictions.csv  ──▶  YOU compute  ──▶  eval_scores.json  ──▶  Clew claim
      (the raw input)          (this @session)     (the COMPUTED source)   (grounded)

Two rules make the chain real (both verified live before this example
shipped):

  1. Write the source file with ``stx.io.save`` — NOT open()/json.dump.
     Only scitex-io's save/load notify the session tracker; raw file I/O
     is INVISIBLE to Clew, so a claim pointing at a raw-written file has
     NO lineage (source_session=None) and the strict gate rejects it.
  2. Do compute + save + add_claim ALL inside ONE ``@stx.session`` main.
     A claim registered in a separate, undecorated script has no owning
     session and is likewise ungrounded.

Run it with ``make solve`` (or ``make tutorial``) from the project root.
"""

import scitex as stx
import scitex_clew as clew


@stx.session
def main(
    data_path: str = "./input/predictions.csv",
    CONFIG=stx.session.INJECTED,
    COLORS=stx.session.INJECTED,
    plt=stx.session.INJECTED,
    rngg=stx.session.INJECTED,
    logger=stx.session.INJECTED,
):
    # 1. LOAD the raw input you were actually given — via stx.io.load so
    #    the read is recorded as a provenance edge (NOT the README table).
    df = stx.io.load(data_path)  # a pandas DataFrame for a .csv

    # 2. COMPUTE the metrics yourself, from that raw input.
    n = len(df)
    correct = int((df["y_true"] == df["y_pred"]).sum())
    accuracy = round(correct / n, 4)
    # 2×2 confusion matrix [[TN, FP], [FN, TP]] — stage 2 plots it.
    confusion = [
        [int(((df["y_true"] == t) & (df["y_pred"] == p)).sum()) for p in (0, 1)]
        for t in (0, 1)
    ]
    logger.info(f"computed accuracy={accuracy} over {n} samples")

    # 3. SAVE the COMPUTED output with stx.io.save. The RETURNED path is
    #    the file the claim will be hash-bound to — capture it, don't
    #    reconstruct it by hand. Saving inside the session records the
    #    write as a tracked OUTPUT (the root of the claim's lineage).
    scores_path = stx.io.save(
        {"accuracy": accuracy, "n_samples": n, "confusion_matrix": confusion},
        "./eval_scores.json",
    )

    # 4. REGISTER a value-grounded Clew claim whose source_file is the
    #    COMPUTED file from step 3 — the line that separates real evidence
    #    from a copied README number.
    claim = clew.add_claim(
        file_path="claims.json",
        claim_type="value",
        line_number=1,
        claim_value=str(accuracy),
        source_file=str(scores_path),  # COMPUTED output, NEVER input/README
    )

    # 5. GATE: a claim only counts once its source is verified (source_file
    #    written inside a tracked session + SHA-256 still matches). If this
    #    is not True the lineage is broken — fix it, never fake it.
    verified = clew.verify_claim(claim.claim_id)
    if verified.get("source_verified") is not True:
        raise RuntimeError(
            f"evidence chain broken for claim {claim.claim_id}: {verified}"
        )
    logger.info(f"claim {claim.claim_id} grounded (source_verified=True)")

    # 6. COMPOSE the answer file by ITERATING verified claims — never by
    #    hand-writing the JSON (a hand-written answer drifts from the data).
    answers = [
        {"task_id": "accuracy", "answer": c.claim_value}
        for c in clew.list_claims(file_path="claims.json")
        if clew.verify_claim(c.claim_id).get("source_verified")
    ]
    stx.io.save(answers, "./answers.json")
    logger.info(f"wrote {len(answers)} verified answer(s)")
    return 0


if __name__ == "__main__":
    main()
