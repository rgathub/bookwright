"""Public package API for the modular PDF-to-EPUB converter."""

from ._version import __version__
from .config import ConversionOptions
from .orchestrator import PDFToEPUBConverter

__all__ = ["ConversionOptions", "PDFToEPUBConverter", "__version__"]
