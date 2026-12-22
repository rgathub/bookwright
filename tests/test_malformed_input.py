"""Damaged input must be reported, not raise. Found by the fuzz targets in fuzz/."""

from __future__ import annotations

import contextlib
import io
import pickle
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from PIL import Image
import pymupdf

from pdf_to_epub import PDFToEPUBConverter, cli
from pdf_to_epub.cbz import convert_pdf_to_cbz
from pdf_to_epub.orchestrator import _parallel_worker_state
from pdf_to_epub.validation import EPUBValidator

CONTAINER = (
    '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
    '<rootfiles><rootfile full-path="content.opf"/></rootfiles></container>'
)
PACKAGE = (
    '<package xmlns="http://www.idpf.org/2007/opf"><manifest>'
    '<item id="p" href="page.xhtml" media-type="application/xhtml+xml"/>'
    '</manifest><spine><itemref idref="p"/></spine></package>'
)
PAGE = '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>Text</p></body></html>'
ENTITY_BOMB = '<!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]><x>&b;</x>'


def broken_page_tree() -> bytes:
    """A PDF that opens and has a page count, but whose first page is missing."""
    with pymupdf.open() as doc:
        doc.new_page()
        doc.xref_set_key(doc.pdf_catalog(), "Pages/Kids", "[null]")
        return doc.tobytes()


class MalformedPdfTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.pdf = self.folder / "broken.pdf"
        self.pdf.write_bytes(broken_page_tree())
        self.output = self.folder / "book.epub"

    def test_mupdf_error_fails_the_conversion(self):
        with pymupdf.open(self.pdf) as doc:
            self.assertEqual(doc.page_count, 1)
            with self.assertRaises(pymupdf.mupdf.FzErrorBase):
                doc[0]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
            io.StringIO()
        ):
            converted = PDFToEPUBConverter(ocr_enabled=False).convert(
                str(self.pdf), str(self.output)
            )
        self.assertFalse(converted)
        self.assertEqual([self.pdf], list(self.folder.iterdir()))

    def test_worker_error_can_be_sent_to_the_parent(self):
        converter = PDFToEPUBConverter(ocr_enabled=False)
        with mock.patch.multiple(
            _parallel_worker_state, converter=converter, pdf_path=str(self.pdf)
        ), self.assertRaisesRegex(RuntimeError, "page tree") as caught:
            PDFToEPUBConverter._process_parallel_page(1)
        self.assertIn("page tree", str(pickle.loads(pickle.dumps(caught.exception))))

    def test_mupdf_error_fails_a_merge(self):
        good = self.folder / "good.pdf"
        with pymupdf.open() as doc:
            doc.new_page().insert_text((72, 72), "Good page")
            doc.save(good)
        args = ["pdf-to-epub", "-i", str(good), str(self.pdf), "-o", str(self.output), "--no-ocr"]
        out = io.StringIO()
        with mock.patch("sys.argv", args), contextlib.redirect_stdout(
            out
        ), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(1, cli.main())
        self.assertIn("Could not process", out.getvalue())
        self.assertFalse(self.output.exists())


class NotAPdfTests(unittest.TestCase):
    """MuPDF opens images and e-books too, whatever the file is called."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.source = self.folder / "image.pdf"
        # A 15-byte GIF that claims to be 2658 x 25125 pixels.
        self.source.write_bytes(b"GIF87ab\n%b\n%\x00\x00\n")
        self.output = self.folder / "book.epub"

    def run_quietly(self, function, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(
            io.StringIO()
        ), mock.patch.object(pymupdf.Page, "get_pixmap") as render:
            result = function(*args)
        render.assert_not_called()
        return result, out.getvalue()

    def test_conversion_is_refused(self):
        for workers in (1, 2):
            with self.subTest(workers=workers):
                converter = PDFToEPUBConverter(ocr_enabled=False, workers=workers)
                converted, out = self.run_quietly(
                    converter.convert, str(self.source), str(self.output)
                )
                self.assertFalse(converted)
                self.assertIn("Not a PDF file", out)
                self.assertEqual([self.source], list(self.folder.iterdir()))

    def test_merge_is_refused(self):
        args = ["pdf-to-epub", "-i", str(self.source), str(self.source), "-o", str(self.output), "--no-ocr"]
        with mock.patch("sys.argv", args):
            code, out = self.run_quietly(cli.main)
        self.assertEqual(1, code)
        self.assertIn("Not a PDF file", out)
        self.assertFalse(self.output.exists())

    def test_cbz_is_refused(self):
        with self.assertRaisesRegex(ValueError, "Not a PDF file"):
            convert_pdf_to_cbz(self.source, self.folder / "book.cbz")
        self.assertEqual([self.source], list(self.folder.iterdir()))


class MalformedEpubTests(unittest.TestCase):
    def validate(self, data: bytes) -> set[str]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "book.epub")
            path.write_bytes(data)
            result = EPUBValidator().validate(path)
        self.assertFalse(result["valid"])
        return {error["code"] for error in result["errors"]}

    def epub(self, **members: str | bytes) -> bytes:
        content = {"container": CONTAINER, "package": PACKAGE, "page": PAGE, **members}
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("mimetype", "application/epub+zip")
            archive.writestr("META-INF/container.xml", content["container"])
            archive.writestr("content.opf", content["package"])
            archive.writestr("page.xhtml", content["page"])
        return buffer.getvalue()

    def test_every_corrupt_entry_is_reported(self):
        for member in (b"<container", b"<package", b"<html"):
            with self.subTest(member=member):
                data = self.epub().replace(member, b"X" + member[1:], 1)
                self.assertIn("corrupt-zip-entry", self.validate(data))

    def test_corrupt_compressed_entries_are_reported(self):
        for method in (zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA):
            with self.subTest(method=method):
                buffer = io.BytesIO()
                with zipfile.ZipFile(buffer, "w", method) as archive:
                    archive.writestr("page.xhtml", PAGE * 50)
                    size = archive.infolist()[0].compress_size
                data = bytearray(buffer.getvalue())
                start = 30 + len("page.xhtml")
                for position in range(start + 12, start + size):
                    data[position] ^= 0xFF
                self.assertIn("corrupt-zip-entry", self.validate(bytes(data)))

    def test_encrypted_and_unsupported_entries_are_reported(self):
        for offset, value in ((8, 1), (10, 99)):  # flag bits, compression method
            with self.subTest(offset=offset):
                data = bytearray(self.epub())
                start = data.rindex(b"PK\x01\x02")
                data[start + offset] = value
                self.assertIn("corrupt-zip-entry", self.validate(bytes(data)))

    def test_xml_entities_are_reported(self):
        for member, code in (
            ("container", "malformed-container"),
            ("package", "malformed-package"),
            ("page", "malformed-xhtml"),
        ):
            with self.subTest(member=member):
                self.assertIn(code, self.validate(self.epub(**{member: ENTITY_BOMB})))

    def test_unknown_xml_encoding_is_reported(self):
        page = '<?xml version="1.0" encoding="no-such-encoding"?>' + PAGE
        self.assertIn("malformed-xhtml", self.validate(self.epub(page=page)))

    def test_damaged_png_is_reported(self):
        buffer = io.BytesIO()
        Image.new("RGB", (8, 8)).save(buffer, "PNG")
        damaged = bytearray(buffer.getvalue())
        damaged[damaged.index(b"IDAT") - 1] ^= 0xFF  # chunk length
        valid, reason = EPUBValidator()._validate_image_bytes(bytes(damaged), "image.png")
        self.assertFalse(valid)
        self.assertIn("cannot be decoded", reason)

    def test_unparsable_link_is_reported(self):
        page = PAGE.replace("Text", '<a href="http://[broken">Text</a>')
        self.assertIn("broken-resource-link", self.validate(self.epub(page=page)))


if __name__ == "__main__":
    unittest.main()
