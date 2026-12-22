"""Regression tests for bugs found in the functional review."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import pymupdf

from pdf_to_epub import cli
from pdf_to_epub.cbz import convert_pdf_to_cbz
from pdf_to_epub.cbz_cli import main as cbz_main
from pdf_to_epub.config import MAX_RENDER_PIXELS, _render_dpi
from pdf_to_epub.orchestrator import PDFToEPUBConverter


def make_pdf(path: Path, pages: list[str], *, size=None, lang=None) -> Path:
    with pymupdf.open() as doc:
        for text in pages:
            page = doc.new_page(**({"width": size[0], "height": size[1]} if size else {}))
            if text:
                page.insert_text((72, 72), text, fontsize=12)
        if lang:
            doc.set_language(lang)
        doc.save(path)
    return path


def run_cli(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    with mock.patch("sys.argv", ["pdf-to-epub", *args]), contextlib.redirect_stdout(
        out
    ), contextlib.redirect_stderr(io.StringIO()):
        code = cli.main()
    return code, out.getvalue()


def xhtml(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        return "".join(
            archive.read(name).decode("utf-8", "ignore")
            for name in archive.namelist()
            if name.endswith(".xhtml")
        )


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)

    def leftovers(self) -> list[str]:
        return [p.name for p in self.tmp.glob("*.tmp")]


class BlankPageTests(TempDirTestCase):
    def test_blank_page_converts(self):
        pdf = make_pdf(self.tmp / "book.pdf", ["Hello", "", "World"])
        output = self.tmp / "book.epub"
        code, out = run_cli("-i", str(pdf), "-o", str(output), "--no-ocr", "--validate")
        self.assertEqual(code, 0, out)
        self.assertIn("World", xhtml(output))
        self.assertEqual(self.leftovers(), [])

    def test_blank_pages_are_in_the_page_list(self):
        pdf = make_pdf(self.tmp / "book.pdf", ["", "Two", "", "Four"])
        output = self.tmp / "book.epub"
        code, out = run_cli("-i", str(pdf), "-o", str(output), "--no-ocr", "--validate")
        self.assertEqual(code, 0, out)
        with zipfile.ZipFile(output) as archive:
            nav = next(
                archive.read(n).decode("utf-8") for n in archive.namelist() if n.endswith("nav.xhtml")
            )
        for page in (2, 3, 4):
            self.assertIn(f"page_{page}.xhtml#page-{page}", nav)

    def test_blank_page_merges(self):
        first = make_pdf(self.tmp / "a.pdf", ["Alpha", ""])
        second = make_pdf(self.tmp / "b.pdf", ["Beta"])
        output = self.tmp / "merged.epub"
        code, out = run_cli("-i", str(first), str(second), "-o", str(output), "--no-ocr")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.leftovers(), [])

    def test_unexpected_error_removes_temporary_file(self):
        pdf = make_pdf(self.tmp / "book.pdf", ["Hello"])
        output = self.tmp / "book.epub"
        converter = PDFToEPUBConverter(ocr_enabled=False)

        def write(path, _book):
            Path(path).write_bytes(b"partial")
            raise LookupError("boom")

        with mock.patch.object(converter._epub_assembler, "write", side_effect=write), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(LookupError):
                converter.convert(str(pdf), str(output))
        self.assertEqual(self.leftovers(), [])
        self.assertFalse(output.exists())


class ParallelWorkerTests(TempDirTestCase):
    def test_workers_use_processes_and_pdf_language(self):
        pdf = make_pdf(self.tmp / "book.pdf", ["One", "Two", "Three"], lang="fr")
        output = self.tmp / "book.epub"
        code, out = run_cli("-i", str(pdf), "-o", str(output), "--no-ocr", "--workers", "2")
        self.assertEqual(code, 0, out)
        text = xhtml(output)
        self.assertIn("Three", text)
        self.assertNotIn('lang="en"', text)
        self.assertIn('lang="fr"', text)

    def test_parallel_pool_is_not_thread_based(self):
        from pdf_to_epub import orchestrator

        self.assertFalse(hasattr(orchestrator, "ThreadPoolExecutor"))


class MergeTests(TempDirTestCase):
    def test_failed_input_keeps_existing_output(self):
        good = make_pdf(self.tmp / "good.pdf", ["Readable"])
        bad = self.tmp / "bad.pdf"
        bad.write_bytes(b"not a pdf")
        output = self.tmp / "merged.epub"
        output.write_bytes(b"previous")
        code, _ = run_cli("-i", str(good), str(bad), "-o", str(output), "--no-ocr")
        self.assertEqual(code, 1)
        self.assertEqual(output.read_bytes(), b"previous")
        self.assertEqual(self.leftovers(), [])

    def test_ocr_cache_key_uses_physical_page(self):
        pdf = make_pdf(self.tmp / "b.pdf", ["x", "y"])
        converter = PDFToEPUBConverter(ocr_cache_dir=str(self.tmp / "c"), resume=True)
        converter._current_pdf_path = str(pdf)
        with pymupdf.open(pdf) as doc:
            calls = []
            with mock.patch.object(
                converter, "_ocr_cache_file", side_effect=lambda n: calls.append(n)
            ), mock.patch.object(converter, "_load_ocr_cache", side_effect=RuntimeError):
                with contextlib.suppress(RuntimeError):
                    converter._ocr_page(doc[1], 7)
        self.assertEqual(calls, [2])


class ConfigTests(TempDirTestCase):
    def config(self, **values) -> Path:
        path = self.tmp / "config.json"
        path.write_text(json.dumps({"ocr_enabled": False, **values}), encoding="utf-8")
        return path

    def test_string_input_is_one_file(self):
        pdf = make_pdf(self.tmp / "a.pdf", ["Hello"])
        output = self.tmp / "a.epub"
        code, out = run_cli("--config", str(self.config(input=str(pdf), output=str(output))))
        self.assertEqual(code, 0, out)
        self.assertTrue(output.is_file())

    def test_bad_values_are_rejected_cleanly(self):
        cases = [
            {"ocr_retry_confidence": "x"},
            {"ocr_confidence_threshold": "x"},
            {"ocr_retry_dpi": "x"},
            {"validate": "no"},
            {"ocr_enabled": "false"},
            {"repeated_header_action": "drop"},
            {"image_placement": "middle"},
            {"quality": True},
        ]
        for value in cases:
            with self.subTest(value=value):
                code, out = run_cli("--config", str(self.config(**value)), "--preflight")
                self.assertEqual(code, 1, out)
                self.assertIn(next(iter(value)), out)

    def test_fractional_value_for_whole_number_option_is_rejected(self):
        code, out = run_cli("--config", str(self.config(quality=70.7)), "--preflight")
        self.assertEqual(code, 1)
        self.assertIn("quality must be a whole number", out)
        code, out = run_cli("--config", str(self.config(quality=70.0)), "--preflight")
        self.assertEqual(code, 0, out)

    def test_numeric_errors_name_the_right_option(self):
        for option in ("quality", "ocr_dpi", "ocr_confidence"):
            with self.subTest(option=option):
                code, out = run_cli("--config", str(self.config(**{option: "x"})), "--preflight")
                self.assertEqual(code, 1)
                self.assertNotIn("max-size", out)


class TitleTests(unittest.TestCase):
    def test_filename_titles(self):
        converter = PDFToEPUBConverter(ocr_enabled=False)
        self.assertEqual(converter._extract_title("harry_potter.pdf"), "harry potter")
        self.assertEqual(converter._extract_title("my-book.pdf"), "my book")
        self.assertEqual(converter._extract_title("日本語.pdf"), "日本語")


class ProgressBarTests(TempDirTestCase):
    def test_bar_is_closed_and_reset(self):
        pdf = make_pdf(self.tmp / "a.pdf", ["Hello"])
        converter = PDFToEPUBConverter(ocr_enabled=False)
        bar = mock.Mock()
        converter._use_tqdm = True
        converter._tqdm_bar = bar
        with contextlib.redirect_stdout(io.StringIO()):
            converter.convert(str(pdf), str(self.tmp / "a.epub"))
        bar.close.assert_called_once()
        self.assertIsNone(converter._tqdm_bar)


class OCRCacheValidationTests(TempDirTestCase):
    def test_malformed_entries_are_a_cache_miss(self):
        converter = PDFToEPUBConverter(ocr_cache_dir=str(self.tmp), resume=True)
        cache = self.tmp / "page.json"
        for results in ([[[0, 0], "t", 0.9, "extra"]], [["bad", "t"]], [[[[0, 0]] * 4, "t", "x", 1]]):
            with self.subTest(results=results):
                cache.write_text(json.dumps({"results": results}), encoding="utf-8")
                self.assertIsNone(converter._load_ocr_cache(cache))


class CoverTests(unittest.TestCase):
    def test_zero_area_page_does_not_divide_by_zero(self):
        converter = PDFToEPUBConverter(ocr_enabled=False)
        page = mock.MagicMock()
        page.rect = pymupdf.Rect(0, 0, 0, 0)
        page.get_images.return_value = [(5,)]
        page.get_image_rects.return_value = [mock.Mock(get_area=lambda: 10)]
        page.get_pixmap.side_effect = RuntimeError
        doc = mock.MagicMock(page_count=1)
        doc.__getitem__.return_value = page
        converter._extract_cover(mock.Mock(), doc)


class CBZCollisionTests(TempDirTestCase):
    def test_case_variant_names_are_not_both_converted(self):
        make_pdf(self.tmp / "a.pdf", ["x"])
        make_pdf(self.tmp / "a.PDF", ["y"])
        if len(list(self.tmp.iterdir())) < 2:
            self.skipTest("case-insensitive filesystem")
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = cbz_main([str(self.tmp), "--dpi", "36"])
        self.assertEqual(code, 1)
        self.assertIn("same output", output.getvalue())


class RenderLimitTests(TempDirTestCase):
    def test_render_dpi_keeps_normal_pages(self):
        page = mock.Mock(rect=pymupdf.Rect(0, 0, 612, 792))
        self.assertEqual(_render_dpi(page, 300), 300)

    def test_render_dpi_caps_huge_pages(self):
        page = mock.Mock(rect=pymupdf.Rect(0, 0, 14400, 14400))
        dpi = _render_dpi(page, 300)
        self.assertLess(dpi, 300)
        self.assertLessEqual((14400 * dpi / 72) ** 2, MAX_RENDER_PIXELS)

    def test_max_pixels_cannot_raise_the_limit(self):
        page = mock.Mock(rect=pymupdf.Rect(0, 0, 14400, 14400))
        self.assertEqual(
            _render_dpi(page, 300, max_pixels=MAX_RENDER_PIXELS * 10),
            _render_dpi(page, 300),
        )

    def test_cover_render_is_limited_by_the_cover_size(self):
        converter = PDFToEPUBConverter(ocr_enabled=False)
        for size, reduced in (((612, 792), False), ((1475, 13944), True)):
            with self.subTest(size=size):
                pdf = make_pdf(self.tmp / "page.pdf", ["x"], size=size)
                with pymupdf.open(pdf) as doc, mock.patch.object(
                    converter, "_resize_image", side_effect=lambda image: image.size
                ):
                    book = mock.Mock()
                    converter._extract_cover(book, doc)
                width, height = book.set_cover.call_args.args[1]
                full = (size[0] * 150 / 72) * (size[1] * 150 / 72)
                self.assertEqual(width * height < full * 0.9, reduced)
                self.assertLessEqual(width * height, 2401 ** 2)
                self.assertGreaterEqual(max(width, height), 1200)

    def test_page_too_large_for_any_dpi_is_not_rendered(self):
        pdf = self.tmp / "tall.pdf"
        # A claimed height that damaged PDFs contain; new_page() cannot make it.
        pdf.write_bytes(
            b"%PDF-1.7\n1 0 obj\n<</Type/Catalog/Pages 2 0 R>>\nendobj\n"
            b"2 0 obj\n<</Type/Pages/Count 1/Kids[3 0 R]>>\nendobj\n"
            b"3 0 obj\n<</Type/Page/Parent 2 0 R"
            b"/MediaBox[0 0 300 30111111111111110]>>\nendobj\n"
            b"trailer<</Root 1 0 R>>\n"
        )
        cbz = self.tmp / "tall.cbz"
        epub = self.tmp / "tall.epub"
        converter = PDFToEPUBConverter(ocr_enabled=False)
        with mock.patch.object(pymupdf.Page, "get_pixmap") as render:
            with self.assertRaisesRegex(ValueError, "too large to render"):
                convert_pdf_to_cbz(pdf, cbz)
            with pymupdf.open(pdf) as doc, self.assertRaisesRegex(
                ValueError, "too large to render"
            ):
                converter._ocr_attempt(doc[0], None, 300, False, True)
            self.assertTrue(converter.convert(str(pdf), str(epub)))
        render.assert_not_called()
        self.assertFalse(cbz.exists())
        self.assertTrue(epub.exists())

    def test_huge_page_is_rendered_within_budget(self):
        pdf = make_pdf(self.tmp / "big.pdf", ["x"], size=(14400, 14400))
        output = self.tmp / "big.cbz"
        budget = 1_000_000
        # get_pixmap rounds each side up, so allow one pixel per side.
        limit = (budget ** 0.5 + 1) ** 2
        with mock.patch("pdf_to_epub.config.MAX_RENDER_PIXELS", budget):
            convert_pdf_to_cbz(pdf, output, dpi=300)
            converter = PDFToEPUBConverter(ocr_enabled=False)
            with pymupdf.open(pdf) as doc, mock.patch.object(
                converter, "_resize_image", side_effect=lambda image: image.size
            ):
                book = mock.Mock()
                converter._extract_cover(book, doc)
        with zipfile.ZipFile(output) as archive:
            data = archive.read(archive.namelist()[0])
        with pymupdf.open(stream=data) as image:
            rect = image[0].rect
            self.assertLessEqual(rect.width * rect.height, limit)
        book.set_cover.assert_called_once()
        width, height = book.set_cover.call_args.args[1]
        self.assertLessEqual(width * height, limit)


if __name__ == "__main__":
    unittest.main()
