"""Centralized structured logging and sensitive-data redaction for Jad-Bot."""
import logging
import os
import re
from typing import Iterable, Optional

_SECRET_PATTERNS = [
    re.compile(r'([?&]key=)[^&\s"\']+', re.IGNORECASE),
    re.compile(r'(x-goog-api-key["\':\s=]+)[^\s"\',}]+', re.IGNORECASE),
    re.compile(r'(Authorization["\':\s=]+Bearer\s+)[^\s"\',}]+', re.IGNORECASE),
    re.compile(r'(X-JAD-Token["\':\s=]+)[^\s"\',}]+', re.IGNORECASE),
    re.compile(r'(bot)\d+:[A-Za-z0-9_-]{20,}'),
    re.compile(r'AIza[0-9A-Za-z_-]{20,}'),
]


def redact_sensitive(text: str, extra_secrets: Optional[Iterable[str]] = None) -> str:
    """Masks API keys, bearer tokens, and secret environment values in text."""
    if not text:
        return text
    result = str(text)

    secrets_to_mask = list(extra_secrets or [])
    for env_key in ("GEMINI_API_KEY", "CRW_API_KEY", "TELEGRAM_BOT_TOKEN", "JAD_API_TOKEN"):
        val = os.environ.get(env_key, "").strip()
        if len(val) >= 6:
            secrets_to_mask.append(val)

    for secret in secrets_to_mask:
        if secret and secret in result:
            result = result.replace(secret, "[REDACTED]")

    for pattern in _SECRET_PATTERNS:
        if pattern.groups >= 1:
            result = pattern.sub(r"\1[REDACTED]", result)
        else:
            result = pattern.sub("[REDACTED]", result)

    return result


class SensitiveDataFilter(logging.Filter):
    """Logging filter that redacts credentials before messages hit stdout/files."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_sensitive(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_sensitive(str(a)) if isinstance(a, str) else a
                    for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: redact_sensitive(str(v)) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    """Configures structured root logging with secret redaction idempotently."""
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        handler.addFilter(SensitiveDataFilter())
        root_logger.addHandler(handler)
    else:
        for h in root_logger.handlers:
            if not any(isinstance(f, SensitiveDataFilter) for f in h.filters):
                h.addFilter(SensitiveDataFilter())

    root_logger.setLevel(level)
    return logging.getLogger("JadBot")
