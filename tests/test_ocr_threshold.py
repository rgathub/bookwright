import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

from pdf_to_epub import ConversionOptions, PDFToEPUBConverter, _engine, cli


def detection(top, text, confidence):
    box = [[10, top], [90, top], [90, top + 5], [10, top + 5]]
    return [box, text, confidence]


DETECTIONS = [
    detection(30, "faint", 0.3),
    detection(50, "middling", 0.5),
    detection(70, "clear", 0.9),
]


class OCRThresholdTests(unittest.TestCase):
    def kept_words(self, converter):
        # Cached detections exercise the real filter without loading EasyOCR.
        converter._load_ocr_cache = lambda _file: (DETECTIONS, [100, 100], None)
        with pymupdf.open() as document:
            body, _header = converter._ocr_page(document.new_page(), 1)
        return body.split()

    def test_default_threshold_drops_text_below_0_4(self):
        self.assertEqual(
            self.kept_words(PDFToEPUBConverter()), ["middling", "clear"]
        )

    def test_threshold_argument_is_applied(self):
        for threshold, expected in (
            (0.0, ["faint", "middling", "clear"]),
            (0.7, ["clear"]),
        ):
            with self.subTest(threshold=threshold):
                converter = PDFToEPUBConverter(ocr_confidence_threshold=threshold)
                self.assertEqual(self.kept_words(converter), expected)

    def test_threshold_in_options_is_applied(self):
        options = ConversionOptions(ocr_confidence_threshold=0.7)
        self.assertEqual(
            self.kept_words(PDFToEPUBConverter(options=options)), ["clear"]
        )

    def test_stricter_of_the_two_minimums_wins(self):
        for confidence, threshold in ((0.7, 0.4), (0.2, 0.7)):
            with self.subTest(confidence=confidence, threshold=threshold):
                converter = PDFToEPUBConverter(
                    ocr_confidence=confidence, ocr_confidence_threshold=threshold
                )
                self.assertEqual(self.kept_words(converter), ["clear"])

    def test_page_workers_use_the_same_settings(self):
        converter = PDFToEPUBConverter(
            ocr_confidence=0.2, ocr_confidence_threshold=0.7
        )
        worker = PDFToEPUBConverter(**converter._worker_options())
        self.assertEqual(worker.ocr_confidence, 0.2)
        self.assertEqual(worker.ocr_confidence_threshold, 0.7)

    def test_options_record_the_arguments(self):
        converter = PDFToEPUBConverter(
            ocr_confidence_threshold=0.7, ocr_retry=False, workers=2
        )
        self.assertEqual(converter.options.ocr_confidence_threshold, 0.7)
        self.assertFalse(converter.options.ocr_retry)
        self.assertEqual(converter.options.workers, 2)

    def test_report_includes_the_threshold(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "report.json"
            converter = PDFToEPUBConverter(
                ocr_enabled=False, report_path=str(report), ocr_confidence_threshold=0.7
            )
            converter._write_report("in.pdf", "out.epub")
            settings = json.loads(report.read_text(encoding="utf-8"))["settings"]
        self.assertEqual(settings["ocr_confidence_threshold"], 0.7)

    def test_command_accepts_both_option_spellings(self):
        with tempfile.TemporaryDirectory() as directory:
            pdf = Path(directory) / "in.pdf"
            pdf.touch()
            for option in (
                "--ocr-confidence-threshold",
                "--ocr_confidence_threshold",
            ):
                arguments = ["pdf-to-epub", "-i", str(pdf), option, "0.7"]
                with self.subTest(option=option), mock.patch.object(
                    sys, "argv", arguments
                ), mock.patch.object(
                    PDFToEPUBConverter, "convert", autospec=True, return_value=True
                ) as convert, contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(cli.main(), 0)
                    converter = convert.call_args.args[0]
                    self.assertEqual(converter.ocr_confidence_threshold, 0.7)


class PyMuPDFImportTests(unittest.TestCase):
    def test_package_does_not_import_deprecated_fitz(self):
        code = (
            "import sys, pdf_to_epub.cli, pdf_to_epub.cbz_cli, pdf_to_epub._engine; "
            "sys.exit('fitz' in sys.modules)"
        )
        result = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_engine_shim_still_exports_fitz_name(self):
        self.assertIs(_engine.fitz, pymupdf)


if __name__ == "__main__":
    unittest.main()
