#!/usr/bin/env python3
"""Stage 3 (figures) — plot the COMPUTED metric, bound to the session.

The idiom this teaches: a figure is DATA, not a side effect. Never call
``matplotlib.pyplot.savefig`` from a session script — the file lands
outside the session's output dir and is invisible to provenance tooling.
Instead build the figure and hand it to ``stx.io.save(fig, ...)`` so it
enters the same DAG as the numbers.

Reads the COMPUTED ``eval_scores.json`` from stage 1 (not the raw input,
not the README) and renders a one-bar accuracy figure. figrecipe's
SCITEX style gives publication-consistent fonts/sizes for free.
"""

import scitex as stx


@stx.session
def main(
    scores_path: str = "./scripts/agent/01_compute_and_claim_out/eval_scores.json",
    CONFIG=stx.session.INJECTED,
    COLORS=stx.session.INJECTED,
    plt=stx.session.INJECTED,
    rngg=stx.session.INJECTED,
    logger=stx.session.INJECTED,
):
    # LOAD the COMPUTED metrics from stage 1 (via stx.io so the read is a
    # tracked provenance edge — the figure descends from the same source).
    scores = stx.io.load(scores_path)
    confusion = scores["confusion_matrix"]
    accuracy = float(scores["accuracy"])

    # BUILD the figure on the injected session ``plt`` (already
    # figrecipe-backed + SCITEX-styled). mm-based sizing is
    # publication-precise (not inch guesses); ``ax.stx_conf_mat`` is a
    # tracked figrecipe primitive so the plotted values enter the figure's
    # data record; ``ax.set_xyt`` records x/y/title in one call so the
    # labels live in the recipe.
    fig, ax = plt.subplots(axes_width_mm=40, axes_height_mm=40)
    ax.stx_conf_mat(
        confusion,
        x_labels=["pred 0", "pred 1"],
        y_labels=["true 0", "true 1"],
    )
    ax.set_xyt("predicted", "true", f"Confusion matrix (acc={accuracy:.3f})")

    # SAVE via stx.io.save so the PNG is bound to this session output
    # (NEVER plt.savefig). The figure now sits in the DAG next to
    # eval_scores.json + claims.json.
    saved = stx.io.save(fig, "./accuracy.png")
    logger.info(f"figure saved -> {saved}")
    return 0


if __name__ == "__main__":
    main()
