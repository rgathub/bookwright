# Architecture

Bookwright converts PDFs with two separate pipelines in one Python package, `pdf_to_epub`:

- **PDF to EPUB** extracts text and images from each page, runs OCR where a page has too little
  text, works out the chapters, and writes a reflowable book.
- **PDF to CBZ** renders each page to an image and stores the images in a ZIP file.

This document explains how the pieces fit together and why. [README.md](README.md) covers
usage, and [CONTRIBUTING.md](CONTRIBUTING.md) covers the development workflow.

## Goals that shape the design

- **Never damage an existing output.** A new EPUB or CBZ replaces the old one only when it
  is complete.
- **PDFs are untrusted.** A damaged or hostile file should fail with a message, not crash or
  use up the computer's memory.
- **OCR is optional.** EasyOCR and PyTorch are large, so everything else works without them.
  A conversion imports them only when a page needs OCR, except that `--report` imports
  PyTorch, if it is installed and OCR is on, to record whether a GPU is available.
- **General rules only.** Heading and chapter detection must not be tuned to one book.

## Modules

Everything is in `src/pdf_to_epub/`.

| Module | Role |
|---|---|
| `cli.py` | The `pdf-to-epub` command: options, config files, and merging several PDFs |
| `orchestrator.py` | `PDFToEPUBConverter`: the overall flow, workers, chapter detection, contents and reports |
| `config.py` | `ConversionOptions`, chapter override files, temporary output files, the render size limit, and the groups of exceptions that damaged files raise |
| `pdf_pages.py` | Metadata, cover, text and images of a PDF page |
| `ocr.py` | EasyOCR, retries and the OCR cache |
| `epub_content.py` | XHTML, the stylesheet, image resizing and writing the EPUB |
| `validation.py` | EPUB checks; `EPUBValidator` also runs them on their own |
| `mupdf_log.py` | Logs MuPDF's messages about damaged PDFs |
| `cbz_cli.py` | The `pdf-to-cbz` command: finding PDFs and running the batch |
| `cbz.py` | Converts one PDF to CBZ |
| `self_check.py` | Quick check that the package loads |
| `_engine.py`, `reference.py` | Support for older imports; new code should not use them |

`PDFToEPUBConverter` is one class put together from mixins: `PDFPageMixin`, `OCRMixin`,
`EPUBContentMixin` and `EPUBValidationMixin`. They share its settings and state through
`self`, so a method in one file can call a method defined in another.

## PDF to EPUB

```
 PDF ──► metadata and cover
     └─► each page: text ──► too little? ──► OCR
                    images                    │
                       └──────────┬───────────┘
                                  ▼
                     one XHTML file per page
                                  │
        all pages: repeated headers, chapters, table of contents
                                  │
                                  ▼
          temporary EPUB ──► validate (optional) ──► replace output
```

### 1. Pages

`process_page` turns one PDF page into one XHTML file, `page_N.xhtml`. A blank page still gets
a file, so page numbers and links stay correct.

- **Text** comes from PyMuPDF with its position and font size. Lines are put in reading order
  (two columns are recognised), grouped into paragraphs, and joined across line breaks.
  Short lines that are larger, bold near the top, or worded like a title become headings.
- **Images** are taken from the PDF, shrunk to `--max-size`, and saved as JPEG. Each is placed
  by its vertical position among the paragraphs, or at the end of the page with
  `--image-placement end`. Vector drawings are not extracted.

### 2. The whole book

Some decisions need every page, so they run after the last one:

1. **Repeated headers.** A short line near the top of at least two pages is a running header.
   It is always listed in the report, and removed with `--repeated-header-action filter`.
2. **Chapters.** Titles come from a contents page if its entries can be matched to other pages,
   and otherwise from lines that look like headings. Entries from `--chapter-overrides` take
   priority for their pages.
3. **Book structure.** Pages are marked as front matter, chapter starts or body, and their
   XHTML is generated again from the data kept for each page.
4. **Table of contents.** It links to the chapter pages. If none were found it has one entry,
   "Start", rather than one per page.

### 3. Writing

The book is written to a temporary file in the output's folder. With `--validate` it is
checked there, and any error stops the conversion; warnings appear only in the report.
`os.replace` then puts it in place in one step. The temporary file is removed on every failure,
and when the conversion is interrupted. EbookLib hides write errors by default, so
`EPUBAssembler.write` makes it raise them.

`convert` returns `False` for the errors that a bad PDF can cause, and for any error while
the EPUB is written. Other exceptions are bugs and are not hidden. `--report` writes the settings, statistics, OCR
confidence and validation results as JSON. A report path that is the input or the output is
refused, and the command line also refuses the chapter overrides and config files. The report
is written straight to its path, so a full disk can leave it incomplete.

### Merging

Merging is done in `cli.py`. It runs the page steps for each PDF in turn, always serially, and
the book steps once over all the pages. Title and cover come from the first PDF. If any input
fails, no EPUB is written, though a report still is.

## OCR (`ocr.py`)

A page is sent to OCR when its own text has fewer than 20 words of two or more letters A–Z.
Text in other scripts doesn't count towards that number.

1. **Image.** An image that covers at least half the page is used directly. Otherwise the page
   is rendered at `--ocr-dpi`. Either way it is shrunk to `--max-size` first.
2. **Recognition.** The EasyOCR reader is created on first use and kept. If the GPU fails on a
   page, that page and the following ones use the CPU.
3. **Retry.** If text was found but its average confidence is below `--ocr-retry-confidence`,
   the page is rendered at a higher DPI with more contrast, and read again. The second result
   is used even if it is worse. The render is shrunk to `--max-size` too, so at the default
   size the higher DPI adds little. `--no-ocr-retry` turns this off.
4. **Clean-up.** Text below the confidence threshold and page numbers at the bottom are
   dropped. A running header is kept apart from the body.

If OCR gives at least 20 words, an image covering the whole page is left out as the scan
itself, unless `--keep-scan-images` is set. If OCR fails, the page keeps its images and the
conversion carries on with a warning.

**Cache.** Each page's raw results are saved as a JSON file in the cache folder, and
read back only with `--resume`. The folder is `--ocr-cache-dir`, or with `--resume` alone, one
beside the output. The file name is a hash of the PDF's path, size and modification time, the
page, and the language, OCR DPI, `--ocr-confidence`, preprocessing, `--max-size` and device.
Changing any of them starts fresh. The retry settings are not included, so results from an
earlier retry can be reused after changing them. `--ocr-confidence-threshold` is applied after
loading, so changing it needs no new OCR.

## Parallel work

| Command | Unit of work | Limit |
|---|---|---|
| `pdf-to-epub --workers N` | A page of one PDF | 4 without OCR, 2 with CPU OCR, 1 with `auto` or `cuda` OCR |
| `pdf-to-cbz --workers N` | A whole PDF | 61, the most a Windows process pool supports |

Workers are processes, because PyMuPDF is not safe to use from several threads.

- **EPUB:** each worker opens the PDF itself and returns finished pages. Only the main process
  builds the book, adding pages in order. MuPDF's errors can't be sent between processes, so a
  worker raises a plain `RuntimeError` with the same message.
- **CBZ:** every worker has its own single-process pool. If a PDF crashes its worker, only that
  PDF fails, and the pool is replaced.

## PDF to CBZ

`pdf-to-cbz` collects the PDFs, skips those that already have a valid CBZ, and runs the rest.
An existing `.cbz` that is not a ZIP file counts as a failure and is left alone, and
`--overwrite` replaces every existing CBZ. If two PDFs would have the same output, the second
one counts as a failure.
`convert_pdf_to_cbz` renders every page as PNG or JPEG into a temporary ZIP file, then replaces
the output. The images are stored without further compression, as they are already compressed.
Page numbers are padded with zeros so that readers sort them correctly.

It shares only the helpers in `config.py` and `mupdf_log.py` with the EPUB pipeline.

## Damaged and hostile PDFs

- **File type.** MuPDF also opens images and e-books. `_require_pdf` refuses them.
- **Render size.** A PDF sets its own page size, so `_render_dpi` lowers the DPI to keep a
  render under about 89 million pixels, and refuses a page that is too large even at 1 DPI.
  The cover has a much lower limit: four times as many pixels as `--max-size`.
- **Embedded images.** Pillow refuses images over about 179 million pixels. MuPDF extracts the
  image first, though, and may decode it in full to do so, with no size limit of Bookwright's
  own. A page image that can't be read is left out with a warning.
- **Messages.** PyMuPDF keeps every warning in memory until it is asked for them.
  `log_mupdf_messages` collects them for each PDF and logs at most 50 different ones, with
  control characters replaced because the text can quote the PDF.
- **XML.** The validator reads EPUB files with `defusedxml`, and reports problems in its result
  instead of raising them.

New code that opens a PDF should use `log_mupdf_messages`, `_require_pdf` and `_render_dpi`,
and catch `_PDF_ERRORS`: MuPDF's errors are not `RuntimeError`s.

## Tests, fuzzing and releases

- **Tests** use `unittest`, build the PDFs they need with PyMuPDF, and run without OCR packages
  or a GPU. CI runs them and builds the package on Windows with the
  newest dependencies, and on Linux with the ones pinned for releases. Real OCR is not tested.
- **Fuzzing** (`fuzz/`) has two targets, run by ClusterFuzzLite: one converts damaged PDFs, the
  other validates damaged EPUBs. Any exception that escapes is a bug.
- **Releases** start from a version tag. One job tests and builds on Linux from packages pinned
  by hash in `.github/release/requirements.txt`. A separate job, which runs none of the
  project's code, publishes the result to PyPI with trusted publishing.
