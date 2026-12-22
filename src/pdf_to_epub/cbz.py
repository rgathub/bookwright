"""Render PDF pages into CBZ (comic book ZIP) archives."""

from __future__ import annotations

import os
from pathlib import Path
import zipfile

import pymupdf

from .config import (
    _discard_temporary_output,
    _render_dpi,
    _require_pdf,
    _temporary_output_path,
)
from .mupdf_log import log_mupdf_messages

IMAGE_EXTENSIONS = {"png": "png", "jpeg": "jpg"}


def convert_pdf_to_cbz(
    pdf_path: str | Path,
    output_path: str | Path,
    dpi: int = 300,
    image_format: str = "png",
    quality: int = 85,
) -> int:
    """Write every page of a PDF to a CBZ and return the page count.

    The archive is built in a temporary file beside the output, which is only
    replaced once every page has been written. ``quality`` applies to JPEG.
    A page so large that it would exceed ``MAX_RENDER_PIXELS`` at ``dpi`` is
    rendered at a lower DPI.
    """
    extension = IMAGE_EXTENSIONS[image_format]
    options = {"jpg_quality": quality} if image_format == "jpeg" else {}
    temporary: Path | None = None
    try:
        with log_mupdf_messages(pdf_path), pymupdf.open(pdf_path) as document:
            _require_pdf(document)
            if document.needs_pass:
                raise ValueError("PDF is password protected")
            pages = document.page_count
            width = len(str(pages))
            temporary = _temporary_output_path(output_path)
            # Page images are already compressed, so store them as they are.
            with zipfile.ZipFile(temporary, "w", zipfile.ZIP_STORED) as archive:
                for number, page in enumerate(document, start=1):
                    image = page.get_pixmap(dpi=_render_dpi(page, dpi), alpha=False)
                    archive.writestr(
                        f"page_{number:0{width}d}.{extension}",
                        image.tobytes(image_format, **options),
                    )
        os.replace(temporary, output_path)
        temporary = None
        return pages
    finally:
        _discard_temporary_output(temporary)
