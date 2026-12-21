"""Write the seed corpus of each fuzz target into a folder.

    python fuzz/make_seeds.py <output-folder>

The seeds are generated so that no PDF or EPUB files are kept in the repository.
"""

import io
from pathlib import Path
import sys
import tempfile
import zipfile

from PIL import Image
import pymupdf

from pdf_to_epub import PDFToEPUBConverter

SEPARATOR = b"\n=====\n"  # as in epub_validator_fuzzer.py
PACKAGE = b"""<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>T</dc:title><dc:language>en</dc:language></metadata>
<manifest><item id="p" href="page.xhtml" media-type="application/xhtml+xml" properties="nav"/>
<item id="i" href="image.png" media-type="image/png"/></manifest>
<spine><itemref idref="p"/></spine></package>"""
PAGE = b"""<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><body>
<nav epub:type="toc"><ol><li><a href="page.xhtml#a">A</a></li></ol></nav>
<section id="a" class="content-section"><h1>A</h1><p>Text</p><img src="image.png" alt="x"/></section>
</body></html>"""


def png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(buffer, "PNG")
    return buffer.getvalue()


def pdf_seeds() -> dict[str, bytes]:
    seeds = {}
    with pymupdf.open() as doc:
        doc.new_page(width=200, height=200)
        seeds["blank.pdf"] = doc.tobytes()
    with pymupdf.open() as doc:
        doc.set_metadata({"title": "Seed", "author": "A", "subject": "S", "keywords": "k"})
        doc.set_language("en")
        for number in (1, 2):
            page = doc.new_page(width=300, height=300)
            page.insert_text((20, 20), "Running header")
            page.insert_text((20, 60), f"Chapter {number}", fontsize=20)
            page.insert_text((20, 100), ["A hyphen-", "ated line.", "Another line."])
        seeds["text.pdf"] = doc.tobytes()
    with pymupdf.open() as doc:
        page = doc.new_page(width=200, height=200)
        page.insert_image(pymupdf.Rect(20, 20, 80, 80), stream=png())
        page.insert_text((20, 120), "Figure 1")
        seeds["image.pdf"] = doc.tobytes()
    return seeds


def epub_seeds() -> dict[str, bytes]:
    with tempfile.TemporaryDirectory() as folder:
        source, output = Path(folder, "in.pdf"), Path(folder, "out.epub")
        source.write_bytes(pdf_seeds()["image.pdf"])
        if not PDFToEPUBConverter(ocr_enabled=False).convert(str(source), str(output)):
            raise SystemExit("Could not make the EPUB seed.")
        return {
            "parts": SEPARATOR.join((PACKAGE, PAGE, png())),
            "book.epub": output.read_bytes(),
        }


def main(output: Path) -> None:
    for target, seeds in (
        ("pdf_to_epub_fuzzer", pdf_seeds()),
        ("epub_validator_fuzzer", epub_seeds()),
    ):
        with zipfile.ZipFile(output / f"{target}_seed_corpus.zip", "w") as archive:
            for name, content in seeds.items():
                archive.writestr(name, content)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
