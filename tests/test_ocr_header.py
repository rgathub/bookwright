import unittest

import pymupdf

from pdf_to_epub import PDFToEPUBConverter

BODY = [
    "The morning fog rolled over the quiet harbour",
    "while fishermen prepared their nets and lines",
    "for another long day upon the open water.",
]


def detection(top, text, left=72):
    right = left + 8 * len(text)
    box = [[left, top], [right, top], [right, top + 14], [left, top + 14]]
    return [box, text, 0.9]


def lines(top, texts=BODY):
    return [detection(top + index * 16, text) for index, text in enumerate(texts)]


class OCRHeaderTests(unittest.TestCase):
    def read(self, results):
        """Return the body lines and header of a 612 by 792 page."""
        converter = PDFToEPUBConverter()
        # Cached detections exercise the real split without loading EasyOCR.
        converter._load_ocr_cache = lambda _file: (results, [612, 792], None)
        with pymupdf.open() as document:
            body, header = converter._ocr_page(document.new_page(), 1)
        self.assertEqual(
            [text for _top, text in converter._last_ocr_segments], body.splitlines()
        )
        return body.splitlines(), header

    def test_body_text_at_the_top_of_the_page_is_kept(self):
        self.assertEqual(self.read(lines(72)), (BODY, ""))

    def test_running_header_is_separated_from_the_text_below_it(self):
        results = [detection(40, "The Harbour Book"), *lines(80)]
        self.assertEqual(self.read(results), (BODY, "The Harbour Book"))

    def test_page_number_beside_a_running_header_is_dropped(self):
        for left in (40, 500):
            with self.subTest(left=left):
                results = [
                    detection(39, "12", left),
                    detection(40, "The Harbour Book", 200),
                    *lines(80),
                ]
                self.assertEqual(self.read(results), (BODY, "The Harbour Book"))

    def test_page_number_alone_stays_out_of_the_body(self):
        results = [detection(40, "12"), *lines(56)]
        self.assertEqual(self.read(results), (BODY, "12"))

    def test_title_below_a_running_header_is_kept(self):
        results = [
            detection(40, "The Harbour Book"),
            detection(90, "Chapter 2 Harbour Days"),
            *lines(130),
        ]
        self.assertEqual(
            self.read(results),
            (["Chapter 2 Harbour Days", *BODY], "The Harbour Book"),
        )

    def test_short_line_below_a_long_first_line_stays_in_order(self):
        texts = ["one two three four five six seven eight nine ten eleven", "the end."]
        self.assertEqual(self.read(lines(40, texts)), (texts, ""))


if __name__ == "__main__":
    unittest.main()
