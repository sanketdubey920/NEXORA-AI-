"""Structured logging with automatic secret and PII redaction."""

import logging
import re
from typing import Any

_REDACTION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"(AIza[0-9A-Za-z\-_]{20,})"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"(AQ\.[0-9A-Za-z\-_]{20,})"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"(tvly-[0-9A-Za-z\-_]{16,})"), "[REDACTED_TAVILY_KEY]"),
    (re.compile(r"([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)"), "[REDACTED_EMAIL]"),
]


def redact_sensitive_text(text: str) -> str:
    """Mask API keys, bearer tokens, and email addresses in log strings."""
    masked = text
    for pattern, replacement in _REDACTION_PATTERNS:
        masked = pattern.sub(replacement, masked)
    return masked


class SensitiveDataFilter(logging.Filter):
    """Logging filter that redacts secrets and emails from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_sensitive_text(record.msg)
        if record.args:
            sanitized_args: list[Any] = []
            for arg in record.args:
                if isinstance(arg, str):
                    sanitized_args.append(redact_sensitive_text(arg))
                else:
                    sanitized_args.append(arg)
            record.args = tuple(sanitized_args)
        return True


def configure_logging(level: int = logging.INFO) -> logging.Logger:
    """Configure application logger with redaction filter."""
    logger = logging.getLogger("career_agent")
    logger.setLevel(level)
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
        handler.setFormatter(formatter)
        handler.addFilter(SensitiveDataFilter())
        logger.addHandler(handler)
    return logger
