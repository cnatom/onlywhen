"""Structured lightweight logger bound to a Config path."""

from __future__ import annotations

import logging
import sys
from pathlib import Path


def get_logger(name: str = "onlywhen", log_file: Path | None = None) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
        if sys.stderr is not None:
            stream = logging.StreamHandler()
            stream.setFormatter(fmt)
            logger.addHandler(stream)
        else:
            logger.addHandler(logging.NullHandler())
    if log_file is not None:
        resolved = str(log_file.resolve())
        has_file = any(
            isinstance(h, logging.FileHandler) and getattr(h, "baseFilename", "") == resolved
            for h in logger.handlers
        )
        if not has_file:
            log_file.parent.mkdir(parents=True, exist_ok=True)
            fh = logging.FileHandler(log_file, encoding="utf-8")
            fh.setFormatter(
                logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
            )
            logger.addHandler(fh)
    return logger
