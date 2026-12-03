"""Tests for scripts/cohorts/_shared/agent_helpers/figure_ocr.py.

Covers:

- ``is_pure_raster_figure`` returns False when a sibling data table
  with the same stem exists (CSV / HTML / TXT / JSON).
- ``is_pure_raster_figure`` returns True for a bare PNG with no
  same-stem sibling table.
- ``try_ocr_figure`` returns ``(None, False)`` cleanly when
  ``pytesseract`` is absent (ImportError path).
- ``try_ocr_figure`` returns ``(None, False)`` when ``pytesseract``
  raises (e.g. ``TesseractNotFoundError``) — verified by mocking the
  module to raise.
- ``try_ocr_figure`` returns ``(text, True)`` on a successful read,
  ``(stripped_text, False)`` when the read is below the min-length
  threshold.

The OCR-success path mocks ``pytesseract.image_to_string`` so the
test suite does NOT need a real tesseract binary. No mock leaks into
production source — the mock lives in the test only (per the
no-mocks-in-source constraint).

stdlib + unittest only.
"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock


# ---------------------------------------------------------------------------
# Load the helper module by path so the test suite is hermetic.
# ---------------------------------------------------------------------------

THIS = Path(__file__).resolve()
REPO_ROOT = THIS.parents[5]
HELPER_PY = (
    REPO_ROOT
    / "scripts"
    / "cohorts"
    / "_shared"
    / "agent_helpers"
    / "figure_ocr.py"
)


def _load_figure_ocr():
    spec = importlib.util.spec_from_file_location(
        "figure_ocr_under_test", HELPER_PY
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["figure_ocr_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


FOCR = _load_figure_ocr()


# ---------------------------------------------------------------------------
# Fixtures: a tiny 1x1 PNG so PIL can open it without external deps.
# ---------------------------------------------------------------------------


# Minimal valid 1x1 PNG (8-bit greyscale, single black pixel),
# generated once with PIL and hard-coded so the fixture does not
# depend on PIL at build time. This lets ``is_pure_raster_figure``
# (pure-stdlib) tests run even on a venv with no Pillow installed.
_TINY_PNG_BYTES = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010800000000"
    "3a7e9b550000000a49444154789c636000000002000148afa471000000"
    "0049454e44ae426082"
)


class TestIsPureRasterFigure(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _png(self, name: str) -> Path:
        p = self.dir / name
        p.write_bytes(_TINY_PNG_BYTES)
        return p

    def test_returns_false_for_missing_file(self):
        self.assertFalse(FOCR.is_pure_raster_figure(self.dir / "nope.png"))

    def test_returns_false_for_non_image_suffix(self):
        p = self.dir / "report.pdf"
        p.write_bytes(b"%PDF-1.4 fake")
        self.assertFalse(FOCR.is_pure_raster_figure(p))

    def test_returns_true_for_lonely_png(self):
        p = self._png("figure-3.png")
        self.assertTrue(FOCR.is_pure_raster_figure(p))

    def test_returns_false_when_same_stem_csv_exists(self):
        p = self._png("figure-3.png")
        (self.dir / "figure-3.csv").write_text("col\n1\n")
        self.assertFalse(FOCR.is_pure_raster_figure(p))

    def test_returns_false_when_same_stem_html_exists(self):
        p = self._png("figure-7.png")
        (self.dir / "figure-7.html").write_text("<html></html>")
        self.assertFalse(FOCR.is_pure_raster_figure(p))

    def test_returns_false_when_same_stem_txt_exists(self):
        p = self._png("results.png")
        (self.dir / "results.txt").write_text("metric: 0.94\n")
        self.assertFalse(FOCR.is_pure_raster_figure(p))

    def test_returns_false_when_same_stem_json_exists(self):
        p = self._png("scores.png")
        (self.dir / "scores.json").write_text('{"x": 1}')
        self.assertFalse(FOCR.is_pure_raster_figure(p))

    def test_returns_true_when_unrelated_table_exists(self):
        # Sibling table with a DIFFERENT stem is fine — figure-3.png
        # is still pure-raster relative to its own stem.
        p = self._png("figure-3.png")
        (self.dir / "metadata.csv").write_text("x\n1\n")
        self.assertTrue(FOCR.is_pure_raster_figure(p))


class TestTryOcrFigure(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.png = self.dir / "axis.png"
        self.png.write_bytes(_TINY_PNG_BYTES)

    def tearDown(self):
        self.tmp.cleanup()

    def test_returns_false_for_missing_file(self):
        text, ok = FOCR.try_ocr_figure(self.dir / "ghost.png")
        self.assertIsNone(text)
        self.assertFalse(ok)

    def test_falls_through_when_pytesseract_missing(self):
        # Force the ImportError branch by hiding both deps from
        # ``importlib``-level lookup. ``try_ocr_figure`` performs a
        # lazy import inside its body, so we patch sys.modules.
        with mock.patch.dict(
            sys.modules,
            {"pytesseract": None, "PIL": None},
            clear=False,
        ):
            text, ok = FOCR.try_ocr_figure(self.png)
        self.assertIsNone(text)
        self.assertFalse(ok)

    @staticmethod
    def _stub_pil_module():
        """Build a stand-in ``PIL`` package whose ``Image.open`` returns
        a context-manager that doesn't touch the real Pillow runtime.
        Lets the test run on venvs where Pillow isn't installed.
        """
        class _StubImg:
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
        pil = types.ModuleType("PIL")
        pil_image = types.ModuleType("PIL.Image")
        pil_image.open = lambda _p: _StubImg()
        pil.Image = pil_image
        return pil, pil_image

    def test_falls_through_when_pytesseract_raises(self):
        # Stand-in module whose ``image_to_string`` raises — simulates
        # a missing tesseract binary (``TesseractNotFoundError``) or a
        # corrupt-image read. ``try_ocr_figure`` must swallow it.
        fake_pyt = types.ModuleType("pytesseract")
        def _boom(_img):
            raise RuntimeError("Tesseract binary not on PATH")
        fake_pyt.image_to_string = _boom
        pil, pil_image = self._stub_pil_module()
        with mock.patch.dict(
            sys.modules,
            {"pytesseract": fake_pyt, "PIL": pil, "PIL.Image": pil_image},
            clear=False,
        ):
            text, ok = FOCR.try_ocr_figure(self.png)
        self.assertIsNone(text)
        self.assertFalse(ok)

    def test_returns_ok_on_successful_read(self):
        # Mock ``pytesseract.image_to_string`` to return text > the
        # min-length threshold so the helper signals ``ok=True``.
        fake_pyt = types.ModuleType("pytesseract")
        fake_pyt.image_to_string = lambda _img: "AUC = 0.94\n"
        pil, pil_image = self._stub_pil_module()
        with mock.patch.dict(
            sys.modules,
            {"pytesseract": fake_pyt, "PIL": pil, "PIL.Image": pil_image},
            clear=False,
        ):
            text, ok = FOCR.try_ocr_figure(self.png)
        self.assertTrue(ok)
        self.assertIn("AUC", text or "")

    def test_low_confidence_text_falls_through(self):
        # A blank / sub-threshold read should NOT count as a successful
        # OCR — the caller falls through to honest abstention.
        fake_pyt = types.ModuleType("pytesseract")
        fake_pyt.image_to_string = lambda _img: "  "
        pil, pil_image = self._stub_pil_module()
        with mock.patch.dict(
            sys.modules,
            {"pytesseract": fake_pyt, "PIL": pil, "PIL.Image": pil_image},
            clear=False,
        ):
            text, ok = FOCR.try_ocr_figure(self.png, min_text_length=4)
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
