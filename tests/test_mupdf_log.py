"""MuPDF's messages are logged, and PyMuPDF's store of them is emptied."""

from __future__ import annotations

import contextlib
import io
import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

from pdf_to_epub import PDFToEPUBConverter, cli
from pdf_to_epub.cbz import convert_pdf_to_cbz
from pdf_to_epub.mupdf_log import MAX_LOGGED_MESSAGES, log_mupdf_messages

LOGGER = "pdf_to_epub.mupdf_log"


def damaged_pdf(path: Path, pages: int = 1) -> Path:
    """Write a PDF that converts, but whose pages use a missing image."""
    with pymupdf.open() as doc:
        for number in range(pages):
            page = doc.new_page()
            page.insert_text((72, 72), f"Page {number + 1}")
            xref = page.get_contents()[0]
            doc.update_stream(xref, doc.xref_stream(xref) + b"\n/Nope%d Do\n" % (number + 1))
        doc.save(path)
    pymupdf.TOOLS.reset_mupdf_warnings()
    return path


class MupdfLogTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.pdf = damaged_pdf(self.folder / "damaged.pdf", pages=2)
        self.output = self.folder / "book.epub"
        self.addCleanup(pymupdf.TOOLS.reset_mupdf_warnings)

    def quietly(self, function, *args):
        self.out, self.err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(self.out), contextlib.redirect_stderr(self.err):
            return function(*args)

    def run_cli(self, *args) -> int:
        with mock.patch("sys.argv", ["pdf-to-epub", "--no-ocr", *map(str, args)]):
            return self.quietly(cli.main)

    def test_conversion_logs_and_empties_the_store(self):
        for workers in (1, 2):
            with self.subTest(workers=workers), self.assertLogs(LOGGER) as logs:
                converter = PDFToEPUBConverter(ocr_enabled=False, workers=workers)
                self.assertTrue(
                    self.quietly(converter.convert, str(self.pdf), str(self.output))
                )
            self.assertIn("syntax error", "\n".join(logs.output))
            self.assertIn(str(self.pdf), logs.output[0])
            self.assertNotIn("MuPDF error", self.out.getvalue())
            self.assertEqual("", pymupdf.TOOLS.mupdf_warnings())

    def test_cbz_and_merge_log_too(self):
        with self.assertLogs(LOGGER):
            convert_pdf_to_cbz(self.pdf, self.folder / "book.cbz", dpi=36)
        with self.assertLogs(LOGGER):
            self.assertEqual(0, self.run_cli("-i", self.pdf, self.pdf, "-o", self.output))
        self.assertEqual("", pymupdf.TOOLS.mupdf_warnings())

    def test_messages_go_to_the_console_by_default(self):
        self.assertEqual(0, self.run_cli("-i", self.pdf, "-o", self.output))
        self.assertIn("syntax error", self.err.getvalue())

    def test_messages_go_to_the_log_file_instead(self):
        log = self.folder / "problems.log"
        log.write_text("earlier line\n", encoding="utf-8")
        self.assertEqual(
            0, self.run_cli("-i", self.pdf, "-o", self.output, "--log-file", log)
        )
        text = log.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("earlier line\n"))
        self.assertIn("syntax error", text)
        self.assertNotIn("syntax error", self.out.getvalue() + self.err.getvalue())
        self.assertEqual([], logging.getLogger("pdf_to_epub").handlers)

    def test_log_file_cannot_overwrite_other_files_or_be_a_folder(self):
        before = self.pdf.read_bytes()
        for path in (self.pdf, self.output, self.folder):
            with self.subTest(path=path):
                self.assertEqual(
                    1, self.run_cli("-i", self.pdf, "-o", self.output, "--log-file", path)
                )
        self.assertEqual(before, self.pdf.read_bytes())
        self.assertFalse(self.output.exists())

    def test_log_file_cannot_be_a_link_to_an_input(self):
        link = self.folder / "link.log"
        os.link(self.pdf, link)
        before = self.pdf.read_bytes()
        self.assertEqual(
            1, self.run_cli("-i", self.pdf, "-o", self.output, "--log-file", link)
        )
        self.assertEqual(before, self.pdf.read_bytes())

    def test_log_file_from_config_must_be_a_name(self):
        config = self.folder / "settings.json"
        config.write_text('{"log_file": 5}', encoding="utf-8")
        self.assertEqual(
            1, self.run_cli("-i", self.pdf, "-o", self.output, "--config", config)
        )
        self.assertIn("must be a file name", self.err.getvalue())

    def test_failed_conversion_still_logs(self):
        source = damaged_pdf(self.folder / "source.pdf", pages=3)
        with pymupdf.open(source) as document:
            pages = int(document.xref_get_key(document.pdf_catalog(), "Pages")[1].split()[0])
            document.xref_set_key(pages, "Kids", f"[{document[0].xref} 0 R {document[1].xref} 0 R null]")
            broken = self.folder / "broken.pdf"
            document.save(broken)
        for workers in (1, 2):
            with self.subTest(workers=workers), self.assertLogs(LOGGER) as logs:
                converter = PDFToEPUBConverter(ocr_enabled=False, workers=workers)
                self.assertFalse(
                    self.quietly(converter.convert, str(broken), str(self.output))
                )
            text = "\n".join(logs.output)
            # Only the page's own worker reads page 2, before page 3 fails.
            self.assertIn("Nope2", text)
            self.assertIn("non-page object", text)

    def test_messages_are_limited_counted_and_cleaned(self):
        with self.assertLogs(LOGGER) as logs, log_mupdf_messages("x.pdf") as extra:
            extra += ["bad\x1b[31m"] * 3
            extra += [f"kind {number}" for number in range(MAX_LOGGED_MESSAGES + 4)]
        self.assertEqual(MAX_LOGGED_MESSAGES + 1, len(logs.output))
        self.assertIn("bad\ufffd[31m (3 times)", logs.output[0])
        self.assertIn("5 more kinds", logs.output[-1])

    def test_repeats_reported_by_mupdf_are_added_to_the_count(self):
        with self.assertLogs(LOGGER) as logs, log_mupdf_messages("x.pdf"):
            for message in ("a", "a", "a", "b", "a"):
                pymupdf.mupdf.fz_warn(message)
        self.assertEqual(
            [f"WARNING:{LOGGER}:x.pdf: MuPDF: a (4 times)", f"WARNING:{LOGGER}:x.pdf: MuPDF: b"],
            logs.output,
        )

    def test_display_setting_is_restored_after_an_error(self):
        shown = pymupdf.TOOLS.mupdf_display_errors()
        self.addCleanup(pymupdf.TOOLS.mupdf_display_errors, shown)
        for setting in (True, False):
            pymupdf.TOOLS.mupdf_display_errors(setting)
            with self.assertRaises(ValueError), log_mupdf_messages("x.pdf"):
                raise ValueError
            self.assertEqual(setting, pymupdf.TOOLS.mupdf_display_errors())


if __name__ == "__main__":
    unittest.main()
