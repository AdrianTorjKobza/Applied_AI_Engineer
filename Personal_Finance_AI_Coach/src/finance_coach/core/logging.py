"""Minimal logging setup. Never log raw prompts, statements or secrets."""

import logging


def configure_logging(level: str = "INFO") -> None:
    """Configure root logging once with a compact key=value friendly format."""
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s level=%(levelname)s logger=%(name)s msg=%(message)s",
    )
