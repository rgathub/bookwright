import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile
from pathlib import Path

import pymupdf

from pdf_to_epub.cbz import convert_pdf_to_cbz
from pdf_to_epub.cbz_cli import main, run_jobs


def make_pdf(path: Path, pages: int = 2) -> Path:
    with pymupdf.open() as document:
        for number in range(pages):
            page = document.new_page(width=72, height=144)
            page.insert_text((10, 50), str(number))
        document.save(path)
    return path


def convert_or_crash(job):
    if job[0].stem == "crash":
        os._exit(1)
    return 1


def convert_or_interrupt(job):
    # A console Ctrl+C also raises KeyboardInterrupt inside the workers.
    if job[0].stem == "interrupt":
        raise KeyboardInterrupt
    job[1].touch()
    return 1


class CBZTestCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def run_cli(self, *arguments) -> tuple[int, str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = main([str(argument) for argument in arguments])
        return code, output.getvalue()

    def names(self) -> list[str]:
        return sorted(path.name for path in self.root.iterdir())


class ConvertTests(CBZTestCase):
    def test_pages_are_stored_in_order_with_padded_names(self):
        pdf = make_pdf(self.root / "book.pdf", pages=10)
        output = self.root / "book.cbz"
        self.assertEqual(convert_pdf_to_cbz(pdf, output, dpi=36), 10)
        with zipfile.ZipFile(output) as archive:
            self.assertEqual(
                archive.namelist(), [f"page_{n:02d}.png" for n in range(1, 11)]
            )
            self.assertIsNone(archive.testzip())

    def test_dpi_controls_image_size(self):
        pdf = make_pdf(self.root / "book.pdf", pages=1)
        output = self.root / "book.cbz"
        convert_pdf_to_cbz(pdf, output, dpi=144)
        with zipfile.ZipFile(output) as archive:
            image = pymupdf.Pixmap(archive.read("page_1.png"))
        self.assertEqual((image.width, image.height), (144, 288))

    def test_jpeg_format(self):
        pdf = make_pdf(self.root / "book.pdf", pages=1)
        output = self.root / "book.cbz"
        convert_pdf_to_cbz(pdf, output, dpi=36, image_format="jpeg", quality=50)
        with zipfile.ZipFile(output) as archive:
            self.assertEqual(archive.namelist(), ["page_1.jpg"])
            self.assertTrue(archive.read("page_1.jpg").startswith(b"\xff\xd8"))

    def test_failure_keeps_existing_output_and_leaves_no_temporary_file(self):
        pdf = self.root / "bad.pdf"
        pdf.write_bytes(b"not a pdf")
        output = self.root / "bad.cbz"
        output.write_bytes(b"original")
        with self.assertRaises(RuntimeError):
            convert_pdf_to_cbz(pdf, output)
        self.assertEqual(output.read_bytes(), b"original")
        self.assertEqual(self.names(), ["bad.cbz", "bad.pdf"])

    def test_password_protected_pdf_is_rejected(self):
        pdf = self.root / "locked.pdf"
        with pymupdf.open() as document:
            document.new_page()
            document.save(
                pdf, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="u", owner_pw="o"
            )
        with self.assertRaisesRegex(ValueError, "password"):
            convert_pdf_to_cbz(pdf, self.root / "locked.cbz")


class CommandTests(CBZTestCase):
    def test_converts_nested_pdfs_whatever_the_extension_case(self):
        (self.root / "nested").mkdir()
        make_pdf(self.root / "one.pdf")
        make_pdf(self.root / "nested" / "two.PDF")
        code, _ = self.run_cli(self.root, "--dpi", 36, "--workers", 2)
        self.assertEqual(code, 0)
        self.assertTrue(zipfile.is_zipfile(self.root / "one.cbz"))
        self.assertTrue(zipfile.is_zipfile(self.root / "nested" / "two.cbz"))

    def test_names_containing_dots_get_separate_outputs(self):
        make_pdf(self.root / "Vol 1.5.pdf")
        make_pdf(self.root / "Vol 1.6.pdf")
        self.run_cli(self.root, "--dpi", 36)
        self.assertEqual(
            self.names(),
            ["Vol 1.5.cbz", "Vol 1.5.pdf", "Vol 1.6.cbz", "Vol 1.6.pdf"],
        )

    def test_folder_named_like_the_pdf_is_untouched(self):
        pdf = make_pdf(self.root / "Book.pdf")
        notes = self.root / "Book" / "notes.txt"
        notes.parent.mkdir()
        notes.write_text("keep")
        self.run_cli(pdf, "--dpi", 36)
        self.assertEqual(notes.read_text(), "keep")
        with zipfile.ZipFile(self.root / "Book.cbz") as archive:
            self.assertNotIn("notes.txt", archive.namelist())

    def test_existing_cbz_is_skipped(self):
        pdf = make_pdf(self.root / "book.pdf")
        self.run_cli(pdf, "--dpi", 36)
        before = (self.root / "book.cbz").read_bytes()
        code, output = self.run_cli(pdf, "--dpi", 72)
        self.assertEqual(code, 0)
        self.assertIn("1 skipped", output)
        self.assertEqual((self.root / "book.cbz").read_bytes(), before)

    def test_broken_existing_cbz_is_reported_not_replaced(self):
        pdf = make_pdf(self.root / "book.pdf")
        broken = self.root / "book.cbz"
        broken.write_bytes(b"partial")
        code, output = self.run_cli(pdf, "--dpi", 36)
        self.assertEqual(code, 1)
        self.assertIn("--overwrite", output)
        self.assertEqual(broken.read_bytes(), b"partial")

    def test_overwrite_replaces_existing_cbz(self):
        pdf = make_pdf(self.root / "book.pdf")
        (self.root / "book.cbz").write_bytes(b"partial")
        code, _ = self.run_cli(pdf, "--dpi", 36, "--overwrite")
        self.assertEqual(code, 0)
        self.assertTrue(zipfile.is_zipfile(self.root / "book.cbz"))

    def test_one_bad_pdf_fails_the_run_but_not_the_others(self):
        make_pdf(self.root / "good.pdf")
        (self.root / "bad.pdf").write_bytes(b"not a pdf")
        code, output = self.run_cli(self.root, "--dpi", 36)
        self.assertEqual(code, 1)
        self.assertIn("1 converted", output)
        self.assertIn("1 failed", output)
        self.assertTrue((self.root / "good.cbz").exists())

    def make_jobs(self, *stems):
        return [
            (self.root / f"{stem}.pdf", self.root / f"{stem}.cbz", 36, "png", 85)
            for stem in stems
        ]

    def test_crashed_worker_fails_only_its_own_pdf(self):
        jobs = self.make_jobs("a", "b", "crash", "c", "d", "e")
        errors = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()):
            with contextlib.redirect_stderr(errors):
                counts = run_jobs(jobs, 2, convert=convert_or_crash)
        self.assertEqual(counts, (5, 1, 0))
        self.assertIn("crash.pdf", errors.getvalue())
        self.assertEqual(errors.getvalue().count("Error converting"), 1)

    def test_interrupt_stops_queued_pdfs(self):
        jobs = self.make_jobs("a", "interrupt", "b", "c")
        with contextlib.redirect_stdout(io.StringIO()):
            counts = run_jobs(jobs, 1, convert=convert_or_interrupt)
        self.assertEqual(counts, (1, 0, 3))
        self.assertEqual(self.names(), ["a.cbz"])

    def test_interrupted_run_prints_summary_and_exits_130(self):
        make_pdf(self.root / "a.pdf")
        with mock.patch("pdf_to_epub.cbz_cli.run_jobs", return_value=(0, 0, 1)):
            code, output = self.run_cli(self.root)
        self.assertEqual(code, 130)
        self.assertIn("1 not converted", output)

    def test_errors_go_to_stderr(self):
        pdf = self.root / "bad.pdf"
        pdf.write_bytes(b"not a pdf")
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            main([str(pdf)])
        self.assertIn("Error converting", errors.getvalue())
        self.assertNotIn("Error", output.getvalue())

    def test_input_file_that_is_not_a_pdf_fails(self):
        notes = self.root / "notes.txt"
        notes.write_text("text")
        code, output = self.run_cli(notes)
        self.assertEqual(code, 1)
        self.assertIn("Not a PDF file", output)

    def test_missing_input_fails(self):
        code, output = self.run_cli(self.root / "missing")
        self.assertEqual(code, 1)
        self.assertIn("not found", output)

    def test_folder_without_pdfs_fails(self):
        code, output = self.run_cli(self.root)
        self.assertEqual(code, 1)
        self.assertIn("No PDF files", output)

    def test_invalid_numbers_are_rejected(self):
        for option, value in (
            ("--workers", 0),
            ("--workers", 62),
            ("--dpi", 0),
            ("--quality", 101),
        ):
            with self.subTest(option=option, value=value):
                with self.assertRaises(SystemExit) as raised:
                    self.run_cli(self.root, option, value)
                self.assertEqual(raised.exception.code, 2)


class OptionalDependencyTests(unittest.TestCase):
    def test_package_imports_without_tqdm(self):
        code = "import sys; sys.modules['tqdm'] = None; import pdf_to_epub"
        result = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
