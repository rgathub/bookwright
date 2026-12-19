import contextlib
import io
import json
import tempfile
import types
import unittest
from fractions import Fraction
from pathlib import Path
from unittest import mock

import pymupdf

from pdf_to_epub import PDFToEPUBConverter


# A number that json rejects, like the numpy.int32 values EasyOCR returns.
ArrayInt = Fraction


def box(top, number=int):
    points = ((10, top), (90, top), (90, top + 5), (10, top + 5))
    return [[number(x), number(y)] for x, y in points]


class OCRCacheTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.cache_dir = self.directory / "cache"
        self.cache_file = self.cache_dir / "page.json"

    def converter(self):
        return PDFToEPUBConverter(
            ocr_cache_dir=str(self.cache_dir), resume=True, ocr_device="cpu"
        )

    def save(self, results):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.converter()._save_ocr_cache(self.cache_file, results, (100, 200))
        return output.getvalue()

    def test_non_json_numbers_survive_a_round_trip(self):
        self.assertEqual(self.save([(box(50, ArrayInt), "word", ArrayInt(1))]), "")
        self.assertEqual(
            self.converter()._load_ocr_cache(self.cache_file),
            ([[box(50), "word", 1.0]], [100, 200]),
        )

    def test_failed_save_leaves_no_file(self):
        for name, failure in (
            ("bad coordinate", contextlib.nullcontext()),
            ("interrupted write", mock.patch("json.dump", self.partial_dump)),
        ):
            coordinate = None if name == "bad coordinate" else 1
            with self.subTest(name), failure:
                output = self.save([([[coordinate, 1]], "word", 0.9)])
                self.assertIn("Could not save OCR cache", output)
                self.assertEqual(list(self.cache_dir.iterdir()), [])

    def test_failed_save_keeps_the_previous_cache(self):
        self.save([(box(50), "good", 0.9)])
        before = self.cache_file.read_bytes()
        with mock.patch("json.dump", self.partial_dump):
            self.save([(box(50), "bad", 0.9)])
        self.assertEqual(self.cache_file.read_bytes(), before)
        self.assertEqual(list(self.cache_dir.iterdir()), [self.cache_file])

    @staticmethod
    def partial_dump(_value, handle):
        handle.write('{"image_size": [')
        raise OSError("disk full")

    def test_resume_replaces_a_truncated_cache_then_reuses_it(self):
        pdf = self.directory / "scan.pdf"
        with pymupdf.open() as document:
            document.new_page()
            document.save(pdf)
        reader = mock.Mock()
        reader.readtext.return_value = [(box(500, ArrayInt), "recognized", 0.9)]
        runtime = {
            "easyocr": types.SimpleNamespace(Reader=lambda *_a, **_k: reader),
            "numpy": types.SimpleNamespace(asarray=lambda image: image),
            "torch": types.SimpleNamespace(),
        }

        def run():
            converter = self.converter()
            converter._current_pdf_path = str(pdf)
            with pymupdf.open(pdf) as document, contextlib.redirect_stdout(
                io.StringIO()
            ):
                text = converter._ocr_page(document[0], 1)
            return text, converter._stats["ocr_cache_hits"]

        converter = self.converter()
        converter._current_pdf_path = str(pdf)
        cache_file = converter._ocr_cache_file(1)
        self.cache_dir.mkdir()
        cache_file.write_text('{"image_size": [1, 2], "results": [[[[', "utf-8")

        with mock.patch.dict("sys.modules", runtime):
            first = run()
            json.loads(cache_file.read_text("utf-8"))
            second = run()
        self.assertEqual(first, (("recognized", ""), 0))
        self.assertEqual(second, (("recognized", ""), 1))
        reader.readtext.assert_called_once()


if __name__ == "__main__":
    unittest.main()
