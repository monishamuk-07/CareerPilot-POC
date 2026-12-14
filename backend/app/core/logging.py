"""Logging setup.

Log records must never contain resume contents, passwords, tokens, or API keys.
Only log identifiers and operation outcomes.
"""

import logging


def configure_logging(level: str = "INFO") -> None:
    """Configure the root logger once with a consistent format."""
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    )
