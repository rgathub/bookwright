"""Command-line adapter for batch PDF-to-CBZ conversion."""

from __future__ import annotations

import argparse
import os
import sys
import zipfile
from collections import deque
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

from .cbz import IMAGE_EXTENSIONS, convert_pdf_to_cbz

# Keep to the most worker processes a Windows process pool supports.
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
        return [source]
    return sorted(
        path
        for path in source.rglob("*")
        if path.suffix.lower() == ".pdf" and path.is_file()
    )


def _convert_job(job: Job) -> int:
    return convert_pdf_to_cbz(*job)


def _print_error(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def run_jobs(
    jobs: list[Job], workers: int, convert: Callable[[Job], int] = _convert_job
) -> tuple[int, int, int]:
    """Convert PDFs in parallel.

    Returns the converted, failed and not-converted counts. The last is only
    non-zero when Ctrl+C stops the batch early.
    """
    converted = failed = 0
    queue = deque(jobs)
    # One single-process pool per worker: a crash breaks only its own pool, so
    # it fails only the PDF that caused it.
    pools = [ProcessPoolExecutor(1) for _ in range(min(workers, len(jobs)))]
    idle = list(range(len(pools)))
    running: dict[Future[int], tuple[int, Job]] = {}
    try:
        while queue or running:
            while queue and idle:
                slot = idle.pop()
                job = queue.popleft()
                running[pools[slot].submit(convert, job)] = (slot, job)
            # Windows cannot interrupt a blocking wait, so wake up regularly.
            done, _ = wait(running, timeout=0.5, return_when=FIRST_COMPLETED)
            for future in done:
                slot, (pdf, output, *_options) = running[future]
                try:
                    pages = future.result()
                except BrokenProcessPool:
                    failed += 1
                    _print_error(f"Error converting {pdf}: the worker process crashed")
                    pools[slot].shutdown()
                    pools[slot] = ProcessPoolExecutor(1)
                except Exception as exc:  # One failure must not stop the batch.
                    failed += 1
                    _print_error(f"Error converting {pdf}: {exc}")
                else:
                    converted += 1
                    print(f"Converted: {pdf} -> {output} ({pages} pages)", flush=True)
                del running[future]
                idle.append(slot)
    except KeyboardInterrupt:
        _print_error("Interrupted, stopping")
    finally:
        for pool in pools:
            pool.shutdown(cancel_futures=True)
    return converted, failed, len(jobs) - converted - failed


def main(argv: list[str] | None = None) -> int:
    """Convert one PDF or a folder of PDFs; return non-zero if any failed."""
    args = _build_parser().parse_args(argv)
    if not args.input.exists():
        _print_error(f"Error: Input not found: {args.input}")
        return 1
    if args.input.is_file() and args.input.suffix.lower() != ".pdf":
        _print_error(f"Error: Not a PDF file: {args.input}")
        return 1
    pdfs = _find_pdfs(args.input)
    if not pdfs:
        _print_error(f"Error: No PDF files found in: {args.input}")
        return 1

    jobs: list[Job] = []
    skipped = broken = 0
    outputs: dict[str, Path] = {}
    for pdf in pdfs:
        output = pdf.with_suffix(".cbz")
        key = os.path.normcase(str(output))
        if key in outputs:
            # a.pdf and a.PDF would both write a.cbz on a case-sensitive system.
            broken += 1
            _print_error(
                f"Error: {pdf} and {outputs[key]} have the same output {output}; "
                "rename one of them."
            )
            continue
        outputs[key] = pdf
        if output.exists() and not args.overwrite:
            if zipfile.is_zipfile(output):
                skipped += 1
                print(f"Skipped, CBZ already exists: {pdf}")
            else:
                broken += 1
                _print_error(
                    f"Error: {output} exists but is not a valid CBZ. "
                    "Delete it or use --overwrite."
                )
            continue
        jobs.append((pdf, output, args.dpi, args.format, args.quality))

    converted, failed, remaining = run_jobs(jobs, args.workers)
    failed += broken
    summary = f"{converted} converted, {skipped} skipped, {failed} failed"
    if remaining:
        print(f"Interrupted: {summary}, {remaining} not converted")
        return 130
    print(f"Done: {summary}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
