"""Tests for conversion options and chapter-override loading."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from pdf_to_epub.config import (
    ConversionOptions,
    _discard_temporary_output,
    _temporary_output_path,
    load_chapter_overrides,
)


class ChapterOverrideTests(unittest.TestCase):
    def test_empty_values_give_no_overrides(self):
        for value in (None, "", {}, []):
            with self.subTest(value=value):
                self.assertEqual(load_chapter_overrides(value), {})

    def test_page_to_title_mapping(self):
        self.assertEqual(load_chapter_overrides({"3": " Intro ", "10": "Two"}), {3: "Intro", 10: "Two"})

    def test_title_to_page_mapping(self):
        self.assertEqual(load_chapter_overrides({"Intro": 3}), {3: "Intro"})

    def test_list_of_entries_and_chapters_key(self):
        value = {"chapters": [{"page": "4", "title": "Four"}, {"page": 9, "title": "Nine"}]}
        self.assertEqual(load_chapter_overrides(value), {4: "Four", 9: "Nine"})

    def test_loads_from_json_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "chapters.json"
            path.write_text(json.dumps({"2": "Start"}), encoding="utf-8")
            self.assertEqual(load_chapter_overrides(str(path)), {2: "Start"})
            self.assertEqual(load_chapter_overrides(path), {2: "Start"})

    def test_invalid_overrides_are_rejected(self):
        cases = [
            {"Intro": [1]},
            42,
            ["not an object"],
            [{"page": "x", "title": "Bad page"}],
            [{"page": True, "title": "Boolean page"}],
            [{"page": False, "title": "Boolean page"}],
            {"Intro": True},
            [{"page": 0, "title": "Zero"}],
            [{"page": 2, "title": "   "}],
            [{"page": 2}],
        ]
        for value in cases:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    load_chapter_overrides(value)


class TemporaryOutputTests(unittest.TestCase):
    def test_temporary_file_sits_beside_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "book.epub"
            temporary = _temporary_output_path(destination)
            self.assertEqual(temporary.parent, destination.parent)
            self.assertTrue(temporary.name.startswith(".book.epub."))
            self.assertTrue(temporary.exists())
            _discard_temporary_output(temporary)
            self.assertFalse(temporary.exists())

    def test_discard_tolerates_missing_or_none(self):
        _discard_temporary_output(None)
        _discard_temporary_output(Path(tempfile.gettempdir()) / "does-not-exist.tmp")


class ConversionOptionsTests(unittest.TestCase):
    def test_as_kwargs_returns_independent_copy(self):
        options = ConversionOptions(layout="preserve")
        kwargs = options.as_kwargs()
        self.assertEqual(kwargs["layout"], "preserve")
        kwargs["layout"] = "compact"
        self.assertEqual(options.layout, "preserve")

    def test_chapter_overrides_are_not_shared(self):
        first, second = ConversionOptions(), ConversionOptions()
        first.chapter_overrides[1] = "One"
        self.assertEqual(second.chapter_overrides, {})


if __name__ == "__main__":
    unittest.main()
