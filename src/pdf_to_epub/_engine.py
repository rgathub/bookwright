"""Backward-compatible exports for the former monolithic engine."""

from .cli import main
from .config import (
    _DECOMPRESSION_ERRORS,
    _IMAGE_ERRORS,
    _discard_temporary_output,
    _temporary_output_path,
)
from .config import load_chapter_overrides as _load_chapter_overrides
from .orchestrator import (
    Image,
    PDFToEPUBConverter,
    _parallel_worker_state,
    epub,
    logger,
)
from .orchestrator import pymupdf as fitz
from .pdf_pages import _same_path

__all__ = [
    "PDFToEPUBConverter", "_same_path", "_temporary_output_path",
    "_discard_temporary_output", "_load_chapter_overrides", "main",
]


if __name__ == "__main__":
    raise SystemExit(main())
