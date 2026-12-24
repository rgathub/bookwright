"""Tests for the pdf-to-epub command line."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import pymupdf

from pdf_to_epub import cli


def make_pdf(path: Path, pages: list[str]) -> Path:
    with pymupdf.open() as doc:
        for text in pages:
            page = doc.new_page()
            page.insert_text((72, 72), text, fontsize=12)
        doc.save(path)
    return path


def run_cli(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    with mock.patch("sys.argv", ["pdf-to-epub", *args]), contextlib.redirect_stdout(
        out
    ), contextlib.redirect_stderr(out):
        code = cli.main()
    return code, out.getvalue()


class CLITestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()


class OutputStreamTests(CLITestCase):
    def run_streams(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.argv", ["pdf-to-epub", *args]), contextlib.redirect_stdout(
            out
        ), contextlib.redirect_stderr(err):
            code = cli.main()
        return code, out.getvalue(), err.getvalue()

    def test_errors_go_to_stderr(self):
        broken = self.tmp / "broken.pdf"
        broken.write_bytes(b"not a pdf")
        output = str(self.tmp / "out.epub")
        for args, message in (
            (("--max-size", "big"), "Error: Invalid max-size"),
            (("--no-ocr", "-i", str(broken), "-o", output), "Error converting"),
            (("--no-ocr", "-i", str(broken), str(broken), "-o", output), "Error: not writing"),
        ):
            with self.subTest(args=args):
                code, out, err = self.run_streams(*args)
                self.assertEqual(1, code)
                self.assertIn(message, err)
                self.assertEqual("", out)

    def test_results_go_to_stdout(self):
        pdf = make_pdf(self.tmp / "in.pdf", ["Some text"])
        code, out, err = self.run_streams(
            "--no-ocr", "-i", str(pdf), "-o", str(self.tmp / "out.epub")
        )
        self.assertEqual(0, code)
        self.assertIn("Successfully converted", out)
        self.assertEqual("", err)


class ArgumentValidationTests(CLITestCase):
    def test_bad_max_size_is_rejected(self):
        code, out = run_cli("--max-size", "big", "--no-ocr")
        self.assertEqual(code, 1)
        self.assertIn("Invalid max-size", out)

    def test_out_of_range_values_are_rejected(self):
        cases = [
            (["--max-size", "0x100"], "max-size dimensions must be positive"),
            (["--ocr-dpi", "0"], "ocr-dpi must be positive"),
            (["--ocr-confidence", "2"], "ocr-confidence must be between 0 and 1"),
            (["--ocr-retry-confidence", "-1"], "ocr-retry-confidence must be between 0 and 1"),
            (["--ocr-retry-dpi", "0"], "ocr-retry-dpi must be positive"),
            (["--quality", "101"], "quality must be between 1 and 100"),
            (["--workers", "0"], "workers must be a positive integer"),
            (["--ocr-confidence-threshold", "1.5"], "ocr-confidence-threshold must be between 0 and 1"),
        ]
        for args, message in cases:
            with self.subTest(args=args):
                code, out = run_cli(*args, "--no-ocr")
                self.assertEqual(code, 1)
                self.assertIn(message, out)

    def test_missing_input_is_rejected(self):
        code, out = run_cli("--no-ocr")
        self.assertEqual(code, 1)
        self.assertIn("at least one input PDF is required", out)

    def test_nonexistent_input_is_rejected(self):
        code, out = run_cli("-i", str(self.tmp / "missing.pdf"), "--no-ocr")
        self.assertEqual(code, 1)
        self.assertIn("Input file not found", out)

    def test_output_cannot_overwrite_input(self):
        pdf = make_pdf(self.tmp / "book.pdf", ["Hello"])
        code, out = run_cli("-i", str(pdf), "-o", str(pdf), "--no-ocr")
        self.assertEqual(code, 1)
        self.assertIn("Output path must differ from input PDF", out)
        self.assertTrue(pdf.is_file())

    def test_bad_chapter_overrides_file_is_rejected(self):
        overrides = self.tmp / "chapters.json"
        overrides.write_text(json.dumps({"Intro": [1]}), encoding="utf-8")
        code, out = run_cli("--chapter-overrides", str(overrides), "--no-ocr")
        self.assertEqual(code, 1)
        self.assertIn("Could not load chapter overrides", out)

    def test_preflight_without_ocr_reports_ready(self):
        code, out = run_cli("--preflight", "--no-ocr")
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["ready"])


class ConfigFileTests(CLITestCase):
    def write_config(self, value) -> Path:
        path = self.tmp / "config.json"
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def test_config_must_be_an_object(self):
        config = self.write_config(["not", "an", "object"])
        code, out = run_cli("--config", str(config))
        self.assertEqual(code, 1)
        self.assertIn("configuration must be a JSON object", out)

    def test_unreadable_config_is_rejected(self):
        code, out = run_cli("--config", str(self.tmp / "missing.json"))
        self.assertEqual(code, 1)
        self.assertIn("Could not load config", out)

    def test_config_values_are_validated(self):
        # Config values skip argparse's type and choice checks, so main() must check them.
        cases = [
            ({"layout": "fancy"}, "layout must be one of: compact, preserve"),
            ({"ocr_device": "tpu"}, "ocr_device must be one of: auto, cpu, cuda"),
            ({"workers": 0}, "workers must be a positive integer"),
        ]
        for value, message in cases:
            with self.subTest(value=value):
                config = self.write_config({"ocr_enabled": False, **value})
                code, out = run_cli("--config", str(config))
                self.assertEqual(code, 1)
                self.assertIn(message, out)

    def test_command_line_overrides_config(self):
        config = self.write_config({"ocr_enabled": False, "quality": 500})
        code, out = run_cli("--config", str(config), "--quality", "80", "--preflight")
        self.assertEqual(code, 0, out)

    def test_unknown_config_keys_are_ignored(self):
        config = self.write_config({"ocr_enabled": False, "not_an_option": 1})
        code, out = run_cli("--config", str(config), "--preflight")
        self.assertEqual(code, 0, out)


class ConversionTests(CLITestCase):
    def epub_text(self, path: Path) -> str:
        with zipfile.ZipFile(path) as archive:
            return "".join(
                archive.read(name).decode("utf-8", "ignore")
                for name in archive.namelist()
                if name.endswith(".xhtml")
            )

    def test_single_pdf_converts_and_validates(self):
        pdf = make_pdf(self.tmp / "book.pdf", ["First page text", "Second page text"])
        output = self.tmp / "book.epub"
        code, out = run_cli("-i", str(pdf), "-o", str(output), "--no-ocr", "--validate")
        self.assertEqual(code, 0, out)
        self.assertIn("Second page text", self.epub_text(output))

    def test_multiple_pdfs_merge_into_one_epub_with_report(self):
        first = make_pdf(self.tmp / "one.pdf", ["Alpha page"])
        second = make_pdf(self.tmp / "two.pdf", ["Beta page"])
        output = self.tmp / "merged.epub"
        report = self.tmp / "report.json"
        code, out = run_cli(
            "-i", str(first), str(second),
            "-o", str(output),
            "--no-ocr", "--validate", "--report", str(report),
        )
        self.assertEqual(code, 0, out)
        self.assertIn("Successfully merged 2 PDF(s)", out)
        text = self.epub_text(output)
        self.assertIn("Alpha page", text)
        self.assertIn("Beta page", text)
        self.assertTrue(json.loads(report.read_text(encoding="utf-8")))
        self.assertEqual([p.name for p in self.tmp.glob("*.tmp")], [])

    def test_merge_reports_unreadable_pdf(self):
        good = make_pdf(self.tmp / "good.pdf", ["Readable page"])
        bad = self.tmp / "bad.pdf"
        bad.write_bytes(b"this is not a pdf")
        output = self.tmp / "merged.epub"
        with contextlib.redirect_stderr(io.StringIO()):
            code, out = run_cli("-i", str(good), str(bad), "-o", str(output), "--no-ocr")
        self.assertEqual(code, 1)
        self.assertIn("Could not process", out)


if __name__ == "__main__":
    unittest.main()
