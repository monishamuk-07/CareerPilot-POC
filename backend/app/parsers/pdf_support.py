"""Shared PyMuPDF configuration.

MuPDF prints warnings about damaged files to stderr. Those messages can quote
fragments of the document, so they are switched off: failures are reported
through exceptions and logged as error types only.
"""

from collections.abc import Iterator
from contextlib import contextmanager

import pymupdf

pymupdf.TOOLS.mupdf_display_errors(False)
pymupdf.TOOLS.mupdf_display_warnings(False)


@contextmanager
def quiet_mupdf() -> Iterator[None]:
    """Run a block with MuPDF's message store cleared before and after."""
    pymupdf.TOOLS.reset_mupdf_warnings()
    try:
        yield
    finally:
        pymupdf.TOOLS.reset_mupdf_warnings()
