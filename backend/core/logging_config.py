import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path


class SecretRedactingFilter(logging.Filter):
    """Redacts API keys and database passwords from log messages."""

    PATTERNS = [
        (re.compile(r"(postgresql(?:\+\w+)?://[^:\s]+:)([^@\s]+)(@)"), r"\1***REDACTED***\3"),
        (re.compile(r"AIza[0-9A-Za-z\-_]{20,}"), "***REDACTED_GEMINI_KEY***"),
    ]

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        for pattern, replacement in self.PATTERNS:
            message = pattern.sub(replacement, message)
        record.msg = message
        record.args = ()
        return True


def setup_logging(log_level: str = "INFO") -> logging.Logger:
    """Initialize application logging with console and rotating file handlers."""
    log_dir = Path("logs")
    log_dir.mkdir(exist_ok=True)

    logger = logging.getLogger("forex_assistant")
    logger.setLevel(getattr(logging, log_level.upper(), logging.INFO))

    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    redactor = SecretRedactingFilter()

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    console_handler.addFilter(redactor)

    file_handler = RotatingFileHandler(
        log_dir / "app.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(redactor)

    logger.addHandler(console_handler)
    logger.addHandler(file_handler)
    return logger