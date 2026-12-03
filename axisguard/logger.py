"""Privacy-preserving rotating local logger for AxisGuard."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import re
import sys

from axisguard.config import get_app_data_dir
from axisguard.security import harden_windows_directory

_LOGGER_ROOT = "axisguard"
_USER_PATH_RE = re.compile(r"([A-Za-z]:\\Users\\)[^\\\s]+", re.IGNORECASE)
_POSIX_USER_RE = re.compile(r"(/home/|/Users/)[^/\s]+")


class PrivacySanitizingFilter(logging.Filter):
    """Sanitize log records against log injection and user-path PII leakage."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            msg = str(record.msg)

        sanitized = msg.replace("\r", " ").replace("\n", " ")
        sanitized = _USER_PATH_RE.sub(r"\1<user>", sanitized)
        sanitized = _POSIX_USER_RE.sub(r"\1<user>", sanitized)
        record.msg = sanitized
        record.args = ()
        return True


def configure_logging(
    log_dir: Path | None = None,
    level: int = logging.INFO,
    console: bool = False,
) -> logging.Logger:
    """Configure bounded local rotating file logging for AxisGuard."""
    logger = logging.getLogger(_LOGGER_ROOT)
    logger.setLevel(level)
    logger.propagate = False

    for existing in list(logger.handlers):
        logger.removeHandler(existing)
        try:
            existing.close()
        except Exception:
            pass

    target_dir = log_dir if log_dir is not None else get_app_data_dir() / "logs"
    harden_windows_directory(target_dir)
    log_file = target_dir / "axisguard.log"

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    privacy_filter = PrivacySanitizingFilter()

    try:
        if not log_file.is_symlink():
            file_handler = RotatingFileHandler(
                filename=str(log_file),
                maxBytes=2 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
            file_handler.setLevel(level)
            file_handler.setFormatter(formatter)
            file_handler.addFilter(privacy_filter)
            logger.addHandler(file_handler)
    except OSError:
        pass

    if console or not logger.handlers:
        stream_handler = logging.StreamHandler(stream=sys.stderr)
        stream_handler.setLevel(level)
        stream_handler.setFormatter(formatter)
        stream_handler.addFilter(privacy_filter)
        logger.addHandler(stream_handler)

    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a namespaced AxisGuard logger."""
    if name.startswith(_LOGGER_ROOT):
        return logging.getLogger(name)
    return logging.getLogger(f"{_LOGGER_ROOT}.{name}")
