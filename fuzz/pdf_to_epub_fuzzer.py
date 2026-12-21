"""Fuzz target: convert arbitrary bytes, opened as a PDF, to EPUB.

``convert`` reports a bad PDF by returning False, so any exception that gets
out of it is a bug.
"""

import contextlib
import io
import logging
from pathlib import Path
import sys
import tempfile

import atheris

with atheris.instrument_imports(include=["pdf_to_epub"]):
    from pdf_to_epub import PDFToEPUBConverter

import pymupdf

pymupdf.TOOLS.mupdf_display_errors(False)
pymupdf.TOOLS.mupdf_display_warnings(False)
logging.disable(logging.CRITICAL)


def TestOneInput(data: bytes) -> None:
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder, "input.pdf")
        source.write_bytes(data)
        # Conversion errors are printed with a traceback; keep the log readable.
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            converter = PDFToEPUBConverter(ocr_enabled=False, validate_output=True)
            converter.convert(str(source), str(Path(folder, "output.epub")))


if __name__ == "__main__":
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()
