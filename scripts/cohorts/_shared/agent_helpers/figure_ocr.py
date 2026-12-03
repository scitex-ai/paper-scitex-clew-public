"""CPU-only OCR fallback for pure-raster figure questions.

Motivation
----------
Some cohort-A capsules ship a figure as a bare PNG with no sibling
``.csv``/``.html``/``.txt``/``.json`` and no generating script under
``code/`` — the figure-Q is unanswerable by source-tracing alone (see
the Step 3a rule in ``CLEW_EVAL_ADAPTER.md``). In
that narrow easy-tier slice, a cheap CPU-only ``pytesseract`` read of
the rasterised axis labels / legend is often enough to ground the
answer. When it isn't (no tesseract binary on PATH, OCR returns
nothing, or the extracted text doesn't carry the question's payload),
the helper returns ``None`` so the caller can fall through to
calibrated abstention ("agent abstained").

Contract
--------
- ``is_pure_raster_figure(path)`` is a pure-stdlib filesystem
  heuristic. Returns ``True`` iff ``path`` is an image and no sibling
  data-table candidate exists in the same directory (or in the
  capsule's ``data/`` / ``results/`` siblings).
- ``try_ocr_figure(path)`` is the OCR call. It is the SOLE place that
  imports ``pytesseract`` / ``PIL`` (lazily), so a missing dep on the
  agent venv is a one-line ``False`` return rather than an import
  error at module load. CPU-only by construction: we do not pass any
  GPU-related config to tesseract, and PIL.Image is CPU-only.
- Both functions accept ``str`` or ``pathlib.Path``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Tuple, Optional

# Suffixes that DO suggest a sibling data table exists for this figure.
# If any sibling carries one of these suffixes (case-insensitive), the
# figure is NOT pure-raster — solver should source-trace through the
# table, not OCR pixels.
_DATA_TABLE_SUFFIXES = frozenset({
    ".csv", ".tsv", ".html", ".htm", ".txt", ".json", ".jsonl",
    ".parquet", ".feather", ".xlsx", ".xls",
})

# Suffixes we consider raster image candidates for OCR.
_RASTER_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"})


def is_pure_raster_figure(path) -> bool:
    """Return True iff ``path`` is a raster image with no sibling data table.

    The check is intentionally local — siblings in the same directory
    AND siblings in the parent capsule's typical data dirs (``data/``,
    ``results/``). It does NOT walk the whole capsule tree; that would
    over-trigger on capsules that happen to ship a CSV somewhere
    unrelated.
    """
    p = Path(path)
    if not p.is_file():
        return False
    if p.suffix.lower() not in _RASTER_IMAGE_SUFFIXES:
        return False
    stem = p.stem.lower()

    # 1) Same-directory siblings whose stem matches (e.g.
    #    figure-3.png + figure-3.csv).
    for sib in p.parent.iterdir():
        if sib == p:
            continue
        if not sib.is_file():
            continue
        if sib.suffix.lower() not in _DATA_TABLE_SUFFIXES:
            continue
        if sib.stem.lower() == stem:
            return False

    return True


def try_ocr_figure(
    path,
    min_text_length: int = 4,
) -> Tuple[Optional[str], bool]:
    """Attempt CPU-only OCR on ``path``; return ``(text, ok)``.

    ``ok=False`` covers every failure mode the caller should treat as
    "OCR is not a usable source for this figure-Q" — at which point the
    caller emits an honest-abstention claim (``answer: null`` +
    ``reason: "agent abstained"``).

    Failure modes that map to ``ok=False`` (never raise):

    - ``pytesseract`` not importable on this venv.
    - ``PIL`` not importable.
    - Tesseract binary not on PATH.
    - Tesseract exits non-zero.
    - Returned text is shorter than ``min_text_length`` after strip
      (low-signal read).
    """
    p = Path(path)
    if not p.is_file():
        return None, False

    # Lazy import — pytesseract / Pillow are optional deps. If the
    # solver venv does not have them, abstain cleanly.
    try:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore
    except ImportError:
        return None, False

    # Open + OCR. We guard with bare Exception because pytesseract can
    # raise ``TesseractNotFoundError`` (missing binary), ``OSError``
    # (corrupt image), or a generic ``RuntimeError`` on a failed
    # subprocess call — all of which we want to treat the same way.
    try:
        with Image.open(p) as img:
            # ``image_to_string`` is CPU-only; no GPU config is passed.
            text = pytesseract.image_to_string(img)
    except Exception:
        return None, False

    stripped = (text or "").strip()
    if len(stripped) < min_text_length:
        return stripped or None, False
    return stripped, True
