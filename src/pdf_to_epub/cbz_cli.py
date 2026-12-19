"""Command-line adapter for batch PDF-to-CBZ conversion."""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Callable
import zipfile

from .cbz import IMAGE_EXTENSIONS, convert_pdf_to_cbz

# Windows cannot wait on more than 61 worker processes.
MAX_WORKERS = 61

# PDF path, CBZ path, DPI, image format, JPEG quality.
Job = tuple[Path, Path, int, str, int]


def _bounded_int(minimum: int, maximum: int | None = None) -> Callable[[str], int]:
    """Return an argparse type accepting integers within the given bounds."""

    def parse(value: str) -> int:
        number = int(value)
        if number < minimum or (maximum is not None and number > maximum):
            limit = f"at least {minimum}"
            if maximum is not None:
                limit = f"between {minimum} and {maximum}"
            raise argparse.ArgumentTypeError(f"must be {limit}")
        return number

    parse.__name__ = "integer"
    return parse


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pdf-to-cbz",
        description="Convert PDF files to CBZ, writing each CBZ beside its PDF",
    )
    parser.add_argument(
        "input", type=Path, help="PDF file, or folder to search recursively"
    )
    parser.add_argument(
        "--workers",
        type=_bounded_int(1, MAX_WORKERS),
        default=4,
        metavar="N",
        help="PDFs to convert at the same time (default: 4)",
    )
    parser.add_argument(
        "--dpi",
        type=_bounded_int(1),
        default=300,
        metavar="N",
        help="Page render resolution (default: 300)",
    )
    parser.add_argument(
        "--format",
        choices=tuple(IMAGE_EXTENSIONS),
        default="png",
        help="Page image format; jpeg gives smaller files (default: png)",
    )
    parser.add_argument(
        "--quality",
        type=_bounded_int(1, 100),
        default=85,
        metavar="N",
        help="JPEG quality from 1 to 100 (default: 85)",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace CBZ files that already exist",
    )
    return parser


def _find_pdfs(source: Path) -> list[Path]:
    if source.is_file():
        return [source] if source.suffix.lower() == ".pdf" else []
    return sorted(
        path
        for path in source.rglob("*")
        if path.suffix.lower() == ".pdf" and path.is_file()
    )


def _convert_job(job: Job) -> int:
    return convert_pdf_to_cbz(*job)


def run_jobs(
    jobs: list[Job], workers: int, convert: Callable[[Job], int] = _convert_job
) -> tuple[int, int]:
    """Convert PDFs in parallel and return the converted and failed counts."""
    if not jobs:
        return 0, 0
    converted = failed = 0
    with ProcessPoolExecutor(max_workers=min(workers, len(jobs))) as executor:
        futures = {executor.submit(convert, job): job for job in jobs}
        for future in as_completed(futures):
            pdf, output = futures[future][:2]
            try:
                pages = future.result()
            except Exception as exc:  # One failure must not stop the batch.
                failed += 1
                print(f"Error converting {pdf}: {exc}", flush=True)
            else:
                converted += 1
                print(f"Converted: {pdf} -> {output} ({pages} pages)", flush=True)
    return converted, failed


def main(argv: list[str] | None = None) -> int:
    """Convert one PDF or a folder of PDFs; return non-zero if any failed."""
    args = _build_parser().parse_args(argv)
    if not args.input.exists():
        print(f"Error: Input not found: {args.input}")
        return 1
    pdfs = _find_pdfs(args.input)
    if not pdfs:
        print(f"Error: No PDF files found in: {args.input}")
        return 1

    jobs: list[Job] = []
    skipped = broken = 0
    for pdf in pdfs:
        output = pdf.with_suffix(".cbz")
        if output.exists() and not args.overwrite:
            if zipfile.is_zipfile(output):
                skipped += 1
                print(f"Skipped, CBZ already exists: {pdf}")
            else:
                broken += 1
                print(
                    f"Error: {output} exists but is not a valid CBZ. "
                    "Delete it or use --overwrite."
                )
            continue
        jobs.append((pdf, output, args.dpi, args.format, args.quality))

    converted, failed = run_jobs(jobs, args.workers)
    failed += broken
    print(f"Done: {converted} converted, {skipped} skipped, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
