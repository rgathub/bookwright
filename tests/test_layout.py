import contextlib
import io
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

import pymupdf

from pdf_to_epub import PDFToEPUBConverter

LINES = [
    "The morning fog rolled over the quiet harbour",
    "while fishermen prepared their nets & lines",
    "for another long day upon the open water",
    "Nobody spoke because the cold air carried",
    "every whisper across the stones and boats",
    "until the lighthouse bell rang seven times",
]
ESCAPED = [line.replace("&", "&amp;") for line in LINES]


def write_lines(page, top, lines=LINES):
    for index, line in enumerate(lines):
        page.insert_text((72, top + index * 15), line, fontsize=12)


class LayoutTests(unittest.TestCase):
    def convert(self, layout, draw, pages=1, results=None, **options):
        """Convert a drawn PDF and return its pages, TOC and statistics."""
        with tempfile.TemporaryDirectory() as directory:
            pdf = Path(directory) / "in.pdf"
            output = Path(directory) / "out.epub"
            with pymupdf.open() as document:
                for number in range(1, pages + 1):
                    draw(document.new_page(), number)
                document.save(pdf)
            converter = PDFToEPUBConverter(
                layout=layout,
                ocr_enabled=results is not None,
                validate_output=True,
                **options,
            )
            # Cached detections exercise OCR handling without loading EasyOCR.
            converter._load_ocr_cache = lambda _file: (results, [612, 792], None)
            log = io.StringIO()
            with contextlib.redirect_stdout(log):
                self.assertTrue(converter.convert(str(pdf), str(output)), log)
            with zipfile.ZipFile(output) as archive:
                content = [
                    archive.read(f"EPUB/page_{number}.xhtml").decode("utf-8")
                    for number in range(1, pages + 1)
                ]
        return content, [link.title for link in converter.links], converter._stats

    def setUp(self):
        original = PDFToEPUBConverter.add_toc

        def add_toc(converter, book, chapters):
            original(converter, book, chapters)
            converter.links = book.toc

        PDFToEPUBConverter.add_toc = add_toc
        self.addCleanup(setattr, PDFToEPUBConverter, "add_toc", original)

    def paragraphs(self, content):
        return [
            re.sub(r"\s*<br\s*/>\s*", "|", paragraph)
            for paragraph in re.findall(r"<p>(.*?)</p>", content, re.DOTALL)
        ]

    def test_native_lines(self):
        for layout, separator in (("compact", " "), ("preserve", "|")):
            with self.subTest(layout):
                content, _toc, _stats = self.convert(
                    layout, lambda page, _number: write_lines(page, 200)
                )
                self.assertEqual(
                    self.paragraphs(content[0]), [separator.join(ESCAPED)]
                )

    def test_preserve_keeps_paragraph_breaks(self):
        def draw(page, _number):
            write_lines(page, 200, ["First line", "ends here."])
            write_lines(page, 260, ["Second line", "ends here."])

        content, _toc, _stats = self.convert("preserve", draw)
        self.assertEqual(
            self.paragraphs(content[0]),
            ["First line|ends here.", "Second line|ends here."],
        )

    def test_preserve_keeps_one_visual_line_together(self):
        def draw(page, _number):
            page.insert_text((72, 200), "two pounds")
            page.insert_text((300, 200), "of flour")
            page.insert_text((72, 215), "one egg")

        content, _toc, _stats = self.convert("preserve", draw)
        self.assertEqual(
            self.paragraphs(content[0]), ["two pounds of flour|one egg"]
        )

    def test_tightly_spaced_ocr_lines_stay_in_order(self):
        # Fifteen points apart, with one line detected as two boxes.
        def detection(left, top, text):
            right = left + 200
            box = [[left, top], [right, top], [right, top + 14], [left, top + 14]]
            return [box, text, 0.9]

        results = [
            detection(72, 200, LINES[0]),
            detection(300, 214, "prepared their nets & lines"),
            detection(71, 216, "while fishermen"),
            detection(70, 230, LINES[2]),
        ]
        for layout, separator in (("compact", " "), ("preserve", "|")):
            with self.subTest(layout):
                content, _toc, _stats = self.convert(
                    layout, lambda _page, _number: None, results=results
                )
                self.assertEqual(
                    self.paragraphs(content[0]), [separator.join(ESCAPED[:3])]
                )

    def test_compact_joins_widely_spaced_ocr_lines(self):
        def detection(top, text):
            box = [[72, top], [400, top], [400, top + 14], [72, top + 14]]
            return [box, text, 0.9]

        results = [
            detection(200 + index * 24, line) for index, line in enumerate(LINES)
        ]
        content, _toc, _stats = self.convert(
            "compact", lambda _page, _number: None, results=results
        )
        self.assertEqual(self.paragraphs(content[0]), [" ".join(ESCAPED)])

    def test_preserve_keeps_book_structure(self):
        body = [*LINES[:2], "for another long day."]
        kept = "|".join([*ESCAPED[:2], body[2]])

        def draw(page, number):
            page.insert_text((72, 40), "The Harbour Book", fontsize=9)
            page.insert_text((72, 130), f"Chapter {number} Harbour", fontsize=22)
            write_lines(page, 200, body)
            pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 10))
            pixmap.clear_with(90)
            page.insert_image(pymupdf.Rect(72, 320, 272, 420), pixmap=pixmap)
            page.insert_text((72, 440), f"Figure {number}: The old wall.")
            write_lines(page, 500, body)

        def structure(layout):
            content, toc, stats = self.convert(
                layout, draw, pages=2, repeated_header_action="filter"
            )
            flat = [re.sub(r"\s*<br\s*/>\s*", " ", page) for page in content]
            return content, flat, toc, stats

        content, flat, toc, stats = structure("preserve")
        _content, compact_flat, compact_toc, compact_stats = structure("compact")
        self.assertEqual(flat, compact_flat)
        self.assertEqual(toc, compact_toc)
        self.assertEqual(toc, ["Chapter 1 Harbour", "Chapter 2 Harbour"])
        self.assertEqual(stats["page_statistics"], compact_stats["page_statistics"])
        self.assertNotIn("The Harbour Book", content[0])
        self.assertIn("Figure 1: The old wall.</figcaption>", content[0])
        before, after = content[0].split("<figure", 1)
        self.assertEqual(self.paragraphs(before), [kept])
        self.assertEqual(self.paragraphs(after)[-1], kept)


if __name__ == "__main__":
    unittest.main()
