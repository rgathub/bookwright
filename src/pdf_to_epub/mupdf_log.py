"""Log the warnings and errors that MuPDF reports while it reads a PDF."""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from itertools import islice

try:
    import pymupdf
except ImportError:
    pymupdf = None

logger = logging.getLogger(__name__)

# Different messages logged per PDF; a badly damaged file can cause thousands.
MAX_LOGGED_MESSAGES = 50
# MuPDF's stand-in for identical messages in a row; N includes the first one.
_REPEATED = re.compile(r"\.\.\. repeated (\d+) times\.\.\.")


def take_mupdf_messages() -> list[str]:
    """Return the messages PyMuPDF has stored, and empty its store.

    PyMuPDF keeps every message until it is asked for them, so a process that
    never asks uses more memory with each damaged PDF.
    """
    if pymupdf is None:
        return []
    return pymupdf.TOOLS.mupdf_warnings().splitlines()


@contextmanager
def log_mupdf_messages(source: object) -> Iterator[list[str]]:
    """Log what MuPDF reports about ``source`` inside the block, as warnings.

    Yields a list for messages collected elsewhere, such as in worker processes.
    PyMuPDF's own printing of errors is off inside the block, so that they do
    not appear twice.
    """
    collected: list[str] = []
    if pymupdf is None:
        yield collected
        return
    # Messages from before this block are not about this source.
    take_mupdf_messages()
    shown = pymupdf.TOOLS.mupdf_display_errors()
    pymupdf.TOOLS.mupdf_display_errors(False)
    try:
        yield collected
    finally:
        pymupdf.TOOLS.mupdf_display_errors(shown)
        _log_messages(source, collected + take_mupdf_messages())


def _log_messages(source: object, messages: list[str]) -> None:
    counts: Counter[str] = Counter()
    previous = None
    for message in messages:
        repeated = _REPEATED.fullmatch(message)
        if repeated and previous is not None:
            counts[previous] += int(repeated[1]) - 1
        else:
            counts[message] += 1
            previous = message
    # In the order they first appeared, as the first is often the cause.
    for message, count in islice(counts.items(), MAX_LOGGED_MESSAGES):
        # The text can quote the PDF, so keep control characters out of the log.
        text = "".join(c if c.isprintable() else "\N{REPLACEMENT CHARACTER}" for c in message)
        times = f" ({count} times)" if count > 1 else ""
        logger.warning("%s: MuPDF: %s%s", source, text, times)
    if len(counts) > MAX_LOGGED_MESSAGES:
        logger.warning(
            "%s: MuPDF: %d more kinds of message not shown",
            source,
            len(counts) - MAX_LOGGED_MESSAGES,
        )
