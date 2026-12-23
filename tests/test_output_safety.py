"""Tests that a failure or a mistyped path never damages the user's files."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from ebooklib import epub
import pymupdf

from pdf_to_epub import PDFToEPUBConverter, cli


class OutputSafetyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.pdf = self.folder / "book.pdf"
        with pymupdf.open() as document:
            document.new_page().insert_text((72, 72), "Some text")
            document.save(self.pdf)
        self.output = self.folder / "book.epub"
        self.output.write_bytes(b"the old book")
        self.report = self.folder / "report.json"
        self.original = self.pdf.read_bytes()

    def convert(self, **options) -> tuple[bool, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            result = PDFToEPUBConverter(ocr_enabled=False, **options).convert(
                str(self.pdf), str(self.output)
            )
        return result, out.getvalue()

    def run_cli(self, *args) -> tuple[int, str]:
        out = io.StringIO()
        argv = ["pdf-to-epub", "--no-ocr", *map(str, args)]
        with (
            mock.patch("sys.argv", argv),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            return cli.main(), out.getvalue()

    def folder_link(self) -> Path:
        """Return another path to the test folder."""
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        link = Path(outside.name) / "link"
        if os.name == "nt":  # Junctions, unlike symbolic links, need no special rights.
            subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(self.folder)],
                check=True, capture_output=True,
            )
            self.addCleanup(os.rmdir, link)
        else:
            link.symlink_to(self.folder, target_is_directory=True)
            self.addCleanup(link.unlink)
        return link

    def assert_files_untouched(self):
        self.assertEqual(self.original, self.pdf.read_bytes())
        self.assertEqual(b"the old book", self.output.read_bytes())
        self.assertEqual([], list(self.folder.glob("*.tmp")) + list(self.folder.glob(".*.tmp")))

    def test_failed_write_keeps_the_old_book(self):
        # A full disk is an OSError; EbookLib can also raise lxml's own errors.
        for error in (OSError(28, "No space left on device"), Exception("other error")):
            with (
                self.subTest(error=error),
                mock.patch.object(epub.EpubWriter, "_write_items", side_effect=error),
            ):
                result, out = self.convert()
                self.assertFalse(result)
                self.assertIn(str(error), out)
                self.assert_files_untouched()

    def test_failed_merge_write_keeps_the_old_book(self):
        for error in (OSError(28, "No space left on device"), Exception("other error")):
            with (
                self.subTest(error=error),
                mock.patch.object(epub.EpubWriter, "_write_items", side_effect=error),
            ):
                code, out = self.run_cli("-i", self.pdf, self.pdf, "-o", self.output)
                self.assertEqual(1, code)
                self.assertIn(str(error), out)
                self.assert_files_untouched()

    def test_report_cannot_overwrite_other_files(self):
        overrides = self.folder / "chapters.json"
        overrides.write_text('{"1": "One"}', encoding="utf-8")
        config = self.folder / "settings.json"
        config.write_text('{"quality": 90}', encoding="utf-8")
        for path in (self.pdf, self.output, overrides, config):
            before = path.read_bytes()
            for inputs in ([self.pdf], [self.pdf, self.pdf]):
                with self.subTest(path=path.name, inputs=len(inputs)):
                    code, out = self.run_cli(
                        "-i", *inputs, "-o", self.output, "--report", path,
                        "--chapter-overrides", overrides, "--config", config,
                    )
                    self.assertEqual(1, code)
                    self.assertIn("The report must differ", out)
                    self.assertEqual(before, path.read_bytes())
                    self.assert_files_untouched()

    def test_report_cannot_be_a_link_to_an_input(self):
        link = self.folder / "report-link.json"
        os.link(self.pdf, link)
        code, _out = self.run_cli("-i", self.pdf, "-o", self.output, "--report", link)
        self.assertEqual(1, code)
        self.assert_files_untouched()

    def test_report_from_config_must_be_a_name(self):
        config = self.folder / "settings.json"
        config.write_text('{"report": 5}', encoding="utf-8")
        code, out = self.run_cli("-i", self.pdf, "-o", self.output, "--config", config)
        self.assertEqual(1, code)
        self.assertIn("The report must be a file name", out)
        self.assert_files_untouched()

    def test_library_report_cannot_overwrite_input_or_output(self):
        for path in (self.pdf, self.output):
            for report in (str(path), path):
                with self.subTest(report=report):
                    result, out = self.convert(report_path=report)
                    self.assertFalse(result)
                    self.assertIn("report", out)
                    self.assert_files_untouched()

    def test_output_cannot_reach_an_input_through_a_link(self):
        alias = self.folder_link() / self.pdf.name
        for inputs in ([self.pdf], [self.pdf, self.pdf]):
            with self.subTest(inputs=len(inputs)):
                code, out = self.run_cli("-i", *inputs, "-o", alias)
                self.assertEqual(1, code)
                self.assertIn("must differ", out)
                self.assert_files_untouched()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            converter = PDFToEPUBConverter(ocr_enabled=False)
            self.assertFalse(converter.convert(str(self.pdf), str(alias)))
        self.assert_files_untouched()

    def test_report_cannot_reach_a_new_output_through_a_link(self):
        link = self.folder_link()
        for number, inputs in enumerate(([self.pdf], [self.pdf, self.pdf])):
            with self.subTest(inputs=len(inputs)):
                output = self.folder / f"new{number}.epub"
                code, out = self.run_cli("-i", *inputs, "-o", output, "--report", link / output.name)
                self.assertEqual(0, code)
                self.assertIn("Could not write report", out)
                self.assertTrue(zipfile.is_zipfile(output))

    def test_report_that_cannot_be_encoded_keeps_the_old_one(self):
        self.report.write_text("old", encoding="utf-8")
        with mock.patch.object(
            PDFToEPUBConverter, "preflight_environment", return_value={"bad": object()}
        ):
            result, out = self.convert(report_path=str(self.report))
        self.assertTrue(result)
        self.assertIn("Could not write report", out)
        self.assertEqual("old", self.report.read_text(encoding="utf-8"))

    def test_merge_leaves_no_temporary_file_when_interrupted(self):
        with (
            mock.patch.object(epub.EpubWriter, "_write_items", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.run_cli("-i", self.pdf, self.pdf, "-o", self.output)
        self.assert_files_untouched()

    def test_unexpected_write_error_is_named(self):
        with mock.patch.object(epub.EpubWriter, "_write_items", side_effect=MemoryError):
            for inputs in ([self.pdf], [self.pdf, self.pdf]):
                with self.subTest(inputs=len(inputs)):
                    code, out = self.run_cli("-i", *inputs, "-o", self.output)
                    self.assertEqual(1, code)
                    self.assertIn("MemoryError", out)
                    self.assert_files_untouched()

    def test_an_existing_report_is_still_replaced(self):
        self.report.write_text("old", encoding="utf-8")
        code, _out = self.run_cli("-i", self.pdf, "-o", self.output, "--report", self.report)
        self.assertEqual(0, code)
        self.assertIn("stats", json.loads(self.report.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
