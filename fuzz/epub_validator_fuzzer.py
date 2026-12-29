"""Fuzz target: validate arbitrary EPUB files.

The validator describes problems in its result, so any exception that gets out
of it is a bug.

Input that starts like a ZIP file is used as the EPUB itself. Anything else is
split on ``SEPARATOR`` into the package document, a page and an image, which
are put into a well-formed archive. Without that, nearly every mutation would
only break a ZIP checksum and never reach the XML checks.
"""

import io
import sys
import tempfile
import zipfile
from pathlib import Path

import atheris

with atheris.instrument_imports(include=["pdf_to_epub"]):
    from pdf_to_epub.validation import EPUBValidator

SEPARATOR = b"\n=====\n"
MEMBERS = ("OEBPS/content.opf", "OEBPS/page.xhtml", "OEBPS/image.png")
CONTAINER = (
    b'<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
    b'<rootfiles><rootfile full-path="OEBPS/content.opf" '
    b'media-type="application/oebps-package+xml"/></rootfiles></container>'
)


def build_epub(data: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("mimetype", b"application/epub+zip")
        archive.writestr("META-INF/container.xml", CONTAINER)
        parts = data.split(SEPARATOR, len(MEMBERS) - 1)
        for name, content in zip(MEMBERS, parts, strict=False):
            archive.writestr(name, content)
    return buffer.getvalue()


def TestOneInput(data: bytes) -> None:
    epub = data if data.startswith(b"PK") else build_epub(data)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "input.epub")
        path.write_bytes(epub)
        EPUBValidator().validate(path)


if __name__ == "__main__":
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()
