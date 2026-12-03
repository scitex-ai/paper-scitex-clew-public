"""Sig-fig-aware float comparison.

A small, reusable comparator that compares two floats at the
significant-figure precision of the *reference* value. Operator's
ask 2026-06-08 (msg 5f101aad1c264c9ebf6a12e17ca2de9c): the existing
verifier's degenerate-PI fallback demanded exact equality
(``lo == reported == hi`` with ``lo = hi = mean``), which is
1e-9-rel-strict in practice and rejects answers that agree with the
published value to its stated precision. Demanding more precision
than the published value claims is not a defensible scoring rule.

This module implements:

- :func:`sigfigs` — count significant figures of a number from its
  shortest-unique Python ``str`` repr. Examples (verified by the
  test fixtures):

  ``sigfigs("0.9996")        -> 4``
  ``sigfigs("0.59375")       -> 5``
  ``sigfigs(0.6733021077)    -> 10``
  ``sigfigs(0.9996)          -> 4``  (Python str matches JSON repr)
  ``sigfigs(0.9990000128746033) -> 16``  (float-noise tail = 16 SF)
  ``sigfigs("1.00e3")        -> 3``
  ``sigfigs(0)               -> 1``

- :func:`is_close_sigfig` — ``math.isclose``-style comparator whose
  ``rel_tol`` is derived from the reference value's sig figs:
  ``rel_tol = factor * 10**(-sigfigs(b))``. Default ``factor=5``
  gives half-ULP at the reference's least significant digit (= the
  threshold below which two values are "indistinguishable at the
  published precision"). ``abs_tol=1e-9`` handles the ``b == 0``
  degenerate case.

Operator's scope-elevation note: this comparator is a candidate to
graduate into ``scitex.stats.is_close_sigfig`` as a reusable
primitive. The TODO is filed in ``.scitex/todo/tasks.yaml`` (id:
``scitex-stats-sigfig-primitive``). Until that lands, the verifier
imports this module locally.
"""

from __future__ import annotations

import math


def sigfigs(x) -> int:
    """Return the count of significant figures of ``x``.

    Inputs of type ``str`` are taken at face value (the caller asserts
    the precision of the published number). Inputs of type ``int`` or
    ``float`` are first converted to their shortest-unique Python
    repr — this matches the JSON repr for clean values like
    ``0.9996``, and preserves the full float-noise tail for values
    that are not exactly representable in binary (e.g.
    ``0.9990000128746033``). For the verifier's purposes, this is
    the right behaviour: an oracle that carries a float-noise tail
    is asserting that the agent must reproduce that float to full
    binary precision.

    Edge cases:

    - Negative values: sign is stripped before counting.
    - Scientific notation: only the mantissa contributes.
    - Pure-integer with trailing zeros (e.g. ``"100"``): trailing
      zeros are ambiguous; conservatively counted as 1 SF. Use
      ``"1.00e2"`` to disambiguate.
    - Zero: 1 SF.
    """
    s = str(x).strip()
    if not s:
        return 0
    # Strip sign.
    if s[0] in ("+", "-"):
        s = s[1:]
    if not s:
        return 0
    # Strip the exponent in scientific notation.
    for sep in ("e", "E"):
        if sep in s:
            s = s.split(sep, 1)[0]
            break
    # Zero is always 1 SF.
    if float(s) == 0:
        return 1
    # Decimal: count digits with leading zeros stripped, but keep
    # trailing zeros after the decimal point.
    if "." in s:
        before, after = s.split(".", 1)
        before = before.lstrip("0")
        if before:
            # Integer part has digits; both halves contribute.
            return len(before + after)
        else:
            # Pure fractional, e.g. "0.0059375" → strip leading
            # zeros from the fractional part, then count.
            return len(after.lstrip("0"))
    # Pure integer with no decimal point: trailing zeros are
    # ambiguous → strip them.
    return len(s.lstrip("0").rstrip("0")) or 1


def is_close_sigfig(a, b, factor: float = 5.0, abs_tol: float = 1e-9) -> bool:
    """``math.isclose`` with ``rel_tol = factor * 10**(-sigfigs(b))``.

    Parameters
    ----------
    a, b : float or str
        ``b`` is the reference (oracle) value; ``a`` is the reported
        (agent) value. ``b`` may be passed as a string to assert a
        specific sig-fig count.
    factor : float
        Multiplier on the half-ULP tolerance. Default 5.0 gives
        half-an-ULP at the reference's least significant digit. Pass
        10.0 to allow up to one full ULP (looser); pass 1.0 for
        strict round-to-same-SF-and-equal.
    abs_tol : float
        Fallback absolute tolerance, used when ``b == 0`` and the
        relative scale is undefined.

    Returns
    -------
    bool
        True iff ``a`` and ``b`` agree at the reference's published
        precision.
    """
    n = sigfigs(b)
    rel = factor * (10 ** (-n))
    a_f = float(a)
    b_f = float(b)
    return math.isclose(a_f, b_f, rel_tol=rel, abs_tol=abs_tol)
