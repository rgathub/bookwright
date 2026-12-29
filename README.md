# Bookwright

[![Open Source Helpers](https://codetriage.com/rgathub/bookwright/badges/users.svg)](https://codetriage.com/rgathub/bookwright)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/rgathub/bookwright/badge)](https://scorecard.dev/viewer/?uri=github.com/rgathub/bookwright)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/19013/badge)](https://www.bestpractices.dev/projects/19013)

Bookwright has two command-line tools for converting PDF files:

- `pdf-to-epub` makes reflowable EPUB books, with optional OCR for scanned pages.
- `pdf-to-cbz` makes CBZ comic archives, with one image per page.

`pdf-to-epub` is also available as a Python library.

> **Testers wanted:** try Bookwright on your own PDFs and e-readers. See [issue #12](https://github.com/rgathub/bookwright/issues/12) for what to test and how to report.

## Setup

You need Python 3.11 or newer. Install Bookwright from PyPI, ideally in a
virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install bookwright
```

This adds both commands, `pdf-to-epub` and `pdf-to-cbz`, without OCR. Add the
extras you need:

| You want | Run |
|---|---|
| OCR on the CPU | `python -m pip install "bookwright[ocr]"` |
| A progress bar | `python -m pip install "bookwright[progress]"` |
| OCR on an NVIDIA GPU | Install the CUDA build of PyTorch first (see below), then `python -m pip install "bookwright[ocr]"` |

The package is called `bookwright` on PyPI. The `pdf-to-epub` package there is a
different project.

### Installing from source

To work on the code, or to use the pinned GPU requirements, clone the repository
instead:

```powershell
git clone https://github.com/rgathub/bookwright.git
cd bookwright
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

Then choose one of these:

| You want | Run |
|---|---|
| OCR on an NVIDIA GPU | `python -m pip install -r requirements.txt` |
| OCR on the CPU | `python -m pip install -r requirements-cpu.txt` |
| No OCR | Nothing here; go to the next step |

Finally, install the project itself:

```powershell
python -m pip install -e .
```

The GPU requirements pin PyTorch builds for CUDA 13.2, so your NVIDIA driver must
support that version. `requirements-gpu.txt` is the same as `requirements.txt`
without the progress bar package. To use the GPU with the PyPI package, install
the same `torch` and `torchvision` builds from `requirements.txt` before
`bookwright[ocr]`.

Check your setup, including OCR and GPU support:

```powershell
pdf-to-epub --preflight
```

If you skipped the OCR packages, add `--no-ocr`.

## Convert to EPUB

Convert a PDF that already contains text:

```powershell
pdf-to-epub -i input.pdf -o output.epub --no-ocr
```

Convert a scanned PDF using the GPU, check the result and save a report:

```powershell
pdf-to-epub -i input.pdf -o output.epub --ocr-device cuda --validate --report report.json
```

Merge several PDFs into one EPUB:

```powershell
pdf-to-epub -i part1.pdf part2.pdf -o merged.epub
```

An existing output file is replaced, but only once the new one is complete and
has passed validation, if enabled. The command exits with status 1 if the
conversion fails. You can also run it as `python -m pdf_to_epub`.

### OCR

OCR is on by default and runs only on pages without enough readable text.

| Option | Effect |
|---|---|
| `--no-ocr` | Turn OCR off |
| `--ocr-device auto\|cpu\|cuda` | Choose the device (default: `auto`) |
| `--ocr-lang en+hi` | Set the EasyOCR language codes (default: `en`) |
| `--ocr-confidence-threshold N` | Drop text below this confidence (default: 0.4) |
| `--ocr-preprocess` | Increase contrast before OCR |
| `--keep-scan-images` | Keep the page scans alongside the recognized text |

If faint text is missing from the EPUB, lower the confidence threshold; 0 keeps
everything. If `--ocr-confidence` is also set, the stricter of the two applies.

To avoid repeating OCR when you convert the same PDF again, use `--resume`. It
saves the results for each page in a folder beside the output, such as
`output.ocr-cache`, and reuses them next time. `--ocr-cache-dir DIR` sets a
different folder; add `--resume` as well to reuse what is saved there. You can
change the confidence threshold without running OCR again. Changing the PDF or
settings such as the language or device starts fresh.

### Other options

| Option | Effect |
|---|---|
| `--chapter-overrides chapters.json` | Set chapter titles by page number |
| `--repeated-header-action filter` | Remove running headers |
| `--layout preserve` | Keep the PDF's line breaks within paragraphs, as for poems or recipes (default: `compact`, which joins the lines) |
| `--quality N`, `--max-size WxH` | Set image quality and size (default: 85, 1200x1200) |
| `--workers N` | Process pages in parallel, for a single PDF |
| `--log-file FILE` | Append MuPDF's messages about damaged PDFs to a file instead of printing them |
| `--progress-bar` | Show a progress bar; needs `tqdm` |
| `--config settings.json` | Load options from a file |

Parallel workers are limited to 4 without OCR and 2 with CPU OCR. GPU and `auto`
OCR always process one page at a time.

A chapter overrides file maps page numbers to titles:

```json
{"1": "Introduction", "12": "Chapter One"}
```

A config file uses the long option names with underscores. Options given on the
command line take priority:

```json
{"ocr_device": "cuda", "quality": 90, "validate": true}
```

Run `pdf-to-epub --help` for every option.

## Convert to CBZ

`pdf-to-cbz` writes a `.cbz` beside each PDF. Give it one PDF, or a folder to
search recursively:

```powershell
pdf-to-cbz "C:\Comics\book.pdf"
pdf-to-cbz "C:\Comics" --workers 8
pdf-to-cbz "C:\Comics" --format jpeg --quality 90 --dpi 200
```

Pages are 300 DPI PNG images by default; JPEG gives smaller files. Four PDFs are
converted at a time unless you set `--workers`.

PDFs that already have a CBZ are skipped. `--overwrite` replaces every existing
CBZ for the PDFs it finds. Without it, an existing `.cbz` that is not a valid ZIP
file counts as a failure and is left alone, since it may be a misnamed RAR comic.

The command exits with status 1 if any file fails. Ctrl+C stops the batch, prints
a summary and exits with status 130. You can also run it as
`python -m pdf_to_epub.cbz_cli`.

## Use it from Python

```python
from pdf_to_epub import ConversionOptions, PDFToEPUBConverter


def show_progress(event):
    print(f"Page {event['page']} of {event['pages']}")


options = ConversionOptions(ocr_enabled=False, progress_callback=show_progress)
converter = PDFToEPUBConverter(options=options)
succeeded = converter.convert("input.pdf", "output.epub")
```

`convert` returns `False` if the conversion fails, and prints errors and warnings
to stderr. Log messages go to loggers
under `pdf_to_epub`; problems that MuPDF finds in a PDF are warnings from
`pdf_to_epub.mupdf_log`.

With `workers` above 1, pages are processed in separate processes. On Windows
and macOS these processes import your script again, so put the conversion under
`if __name__ == "__main__":`.

To make a CBZ, which returns the number of pages or raises an exception:

```python
from pdf_to_epub.cbz import convert_pdf_to_cbz

pages = convert_pdf_to_cbz("input.pdf", "output.cbz", dpi=200, image_format="jpeg")
```

## Development

Run the tests, which need no OCR packages or GPU:

```powershell
python -m unittest discover -s tests -v
```

Check the code with [Ruff](https://docs.astral.sh/ruff/):

```powershell
python -m pip install ruff==0.17.8
python -m ruff check .
```

Build the wheel and source archive into `dist\`:

```powershell
python -m pip install build
python -m build
```

GitHub Actions runs the tests and the build for every pull request and every push
to `main`: on Windows with the newest dependencies, and on Linux with the exact
versions that releases are built from. The Windows job also runs Ruff. OCR is not
tested.

The fuzz targets in `fuzz\` feed damaged PDF and EPUB files to Bookwright. GitHub
Actions runs them with [ClusterFuzzLite](https://google.github.io/clusterfuzzlite/)
on pull requests that change the code, and for longer every week. When one finds a
crash, the workflow run has the file that caused it as an artifact.

### Project layout

[ARCHITECTURE.md](https://github.com/rgathub/bookwright/blob/main/ARCHITECTURE.md) explains how the code fits together. Everything
is in `src\pdf_to_epub\`:

| File | Purpose |
|---|---|
| `cli.py` | `pdf-to-epub` command |
| `orchestrator.py` | EPUB conversion API and overall flow |
| `config.py` | Conversion options and temporary output files |
| `pdf_pages.py` | PDF text and image extraction |
| `ocr.py` | EasyOCR, retries and caching |
| `epub_content.py` | EPUB content and assembly |
| `validation.py` | EPUB checks |
| `mupdf_log.py` | Logging of MuPDF's messages about damaged PDFs |
| `cbz_cli.py` | `pdf-to-cbz` command |
| `cbz.py` | CBZ conversion |
| `self_check.py` | Quick check that the package loads |
| `_engine.py`, `reference.py` | Support for older imports |

### Releases

The version is set in `src\pdf_to_epub\_version.py`. Pushing a matching tag, such
as `v0.1.0`, runs the tests and publishes the package to PyPI as `bookwright`.
PyPI does not allow a published version to be replaced.

Releases use PyPI trusted publishing from the `release.yml` workflow and its
`pypi` environment, so no API token is stored. `main` is protected, so bump the
version in a pull request and tag the merge commit after it merges.

## License

Bookwright's own code is under the [MIT License](https://github.com/rgathub/bookwright/blob/main/LICENSE).

It depends on [PyMuPDF](https://pymupdf.readthedocs.io/), which is available
under the GNU AGPL 3.0 or a commercial license from Artifex, and on
[EbookLib](https://github.com/aerkalov/ebooklib), which is under the GNU AGPL
3.0 or later. Those licenses apply to those packages. If you distribute
Bookwright together with them, or offer a modified version to others over a
network, check that you meet their terms.
