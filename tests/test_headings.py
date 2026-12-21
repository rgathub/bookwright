"""Heading and contents detection must not depend on any one book's title."""

import unittest
from types import SimpleNamespace

from pdf_to_epub import ConversionOptions, PDFToEPUBConverter

TITLE = "An Actor's Actor"
# OCR often drops the apostrophe.
SPELLINGS = [TITLE, "An Actors Actor"]


def page(number, text, headings=()):
    return SimpleNamespace(
        page_number=number,
        file_name=f"page_{number}.xhtml",
        source_text=text,
        _page_metadata={
            "semantic_segments": [
                {"kind": "heading", "text": heading} for heading in headings
            ]
        },
    )


class BookTitleTests(unittest.TestCase):
    def setUp(self):
        self.converter = PDFToEPUBConverter(
            options=ConversionOptions(ocr_enabled=False)
        )

    def test_heading_containing_the_title_is_a_heading(self):
        for title in SPELLINGS:
            with self.subTest(title=title):
                self.assertTrue(
                    self.converter._looks_like_chapter_heading(title.upper())
                )
                self.assertTrue(
                    self.converter._looks_like_chapter_heading(f"Chapter 3: {title}")
                )

    def test_page_heading_lines_keep_the_title(self):
        for title in SPELLINGS:
            with self.subTest(title=title):
                chapter = page(5, f"{title}\nThe stage was dark when she arrived.")
                self.assertEqual(self.converter._page_heading_lines(chapter)[0], title)

    def test_contents_entry_containing_the_title_is_kept_whole(self):
        for title in SPELLINGS:
            with self.subTest(title=title):
                chapters = [
                    page(1, f"Contents\n1. The Early Years .... 2\n2. {title} .... 3"),
                    page(2, "The Early Years\nShe was born by the sea.", ["The Early Years"]),
                    page(3, f"{title}\nHis first role came late.", [title]),
                ]
                entries = self.converter._identify_contents_entries(chapters)
                self.assertEqual(
                    [(chapter.page_number, entry) for chapter, entry in entries],
                    [(2, "The Early Years"), (3, title)],
                )

    def test_running_header_is_not_joined_to_a_contents_entry(self):
        # The list continues on a page that starts with the book's running header.
        self.converter._stats["repeated_headers"] = [TITLE.upper().casefold()]
        chapters = [
            page(1, f"Contents\n1. The Early Years .... 3\n2. A Versatile Actor"),
            page(2, f"{TITLE.upper()}\n3. Final Curtain .... 4\n4. Afterword .... 5"),
            page(3, "A Versatile Actor\nHe played every part.", ["A Versatile Actor"]),
            page(4, "Final Curtain\nThe lights went down.", ["Final Curtain"]),
        ]
        entries = self.converter._identify_contents_entries(chapters)
        self.assertEqual(
            [(chapter.page_number, entry) for chapter, entry in entries],
            [(3, "A Versatile Actor"), (4, "Final Curtain")],
        )


if __name__ == "__main__":
    unittest.main()
