"""Opt-in rotating file logger with automatic secret redaction."""
import logging
import os
import re
import sys
import threading
from logging.handlers import RotatingFileHandler

_CRASH_HOOK_LOCK = threading.Lock()
_CRASH_HOOK_INSTALLED = False
_ORIG_EXCEPTHOOK = sys.excepthook

_REDACTION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"sessionid=[^;\s]+", re.IGNORECASE), "sessionid=[REDACTED]"),
    (re.compile(r"auth_token=[^;\s]+", re.IGNORECASE), "auth_token=[REDACTED]"),
    (re.compile(r"sp_dc=[^;\s]+", re.IGNORECASE), "sp_dc=[REDACTED]"),
    (re.compile(r"(Authorization|Cookie)\s*:\s*[^\r\n]+", re.IGNORECASE), r"\1: [REDACTED]"),
    (re.compile(r"(https?://)[^:/@\s]+:[^@\s]+@"), r"\1[REDACTED]@"),
]


def redact_secrets(text: str) -> str:
    """Mask session tokens, auth headers, and embedded proxy credentials."""
    redacted = text
    for pattern, repl in _REDACTION_PATTERNS:
        redacted = pattern.sub(repl, redacted)
    return redacted


class SecretRedactionFilter(logging.Filter):
    """Logging filter that strips secrets from log messages before disk output."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            record.msg = redact_secrets(msg)
            record.args = None
        except Exception:
            pass
        return True


def configure_logging(debug: bool = False) -> logging.Logger:
    """Configure the file-only haustus logger without emitting terminal output."""
    from .config import _get_private_state_dir

    log_dir = _get_private_state_dir("logs")
    log_path = os.path.abspath(os.path.join(log_dir, "haustus.log"))
    is_debug = bool(debug or os.environ.get("HAUSTUS_DEBUG") == "1")
    level = logging.DEBUG if is_debug else logging.INFO

    logger = logging.getLogger("haustus")
    logger.propagate = False
    logger.setLevel(level)

    target_handler: RotatingFileHandler | None = None
    for handler in list(logger.handlers):
        if isinstance(handler, RotatingFileHandler) and os.path.abspath(handler.baseFilename) == log_path:
            target_handler = handler
        else:
            logger.removeHandler(handler)
            try:
                handler.close()
            except OSError:
                pass

    if target_handler is None:
        target_handler = RotatingFileHandler(
            log_path,
            maxBytes=2 * 1024 * 1024,
            backupCount=2,
            encoding="utf-8",
        )
        formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        target_handler.setFormatter(formatter)
        target_handler.addFilter(SecretRedactionFilter())
        logger.addHandler(target_handler)

    target_handler.setLevel(level)

    if os.name == "posix" and os.path.isfile(log_path):
        try:
            os.chmod(log_path, 0o600)
        except OSError:
            pass

    if is_debug:
        logger.debug("Debug logging enabled (level=DEBUG)")

    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the haustus namespace."""
    return logging.getLogger(f"haustus.{name}")


def get_log_files() -> list[str]:
    """Return existing rotating haustus.log file paths newest-first."""
    from .config import _get_private_state_dir

    log_dir = _get_private_state_dir("logs")
    candidates = ("haustus.log", "haustus.log.1", "haustus.log.2")
    return [
        os.path.abspath(os.path.join(log_dir, name))
        for name in candidates
        if os.path.isfile(os.path.join(log_dir, name))
    ]


def flush_logging() -> None:
    """Flush all handlers attached to the haustus logger."""
    root = logging.getLogger("haustus")
    for handler in list(root.handlers):
        try:
            handler.flush()
        except OSError:
            pass


def install_crash_hook() -> None:
    """Install idempotent sys.excepthook capturing unhandled exceptions to haustus.log."""
    global _CRASH_HOOK_INSTALLED, _ORIG_EXCEPTHOOK
    with _CRASH_HOOK_LOCK:
        if _CRASH_HOOK_INSTALLED:
            return
        _ORIG_EXCEPTHOOK = sys.excepthook

        def _crash_excepthook(exc_type, exc_value, exc_tb) -> None:
            if issubclass(exc_type, KeyboardInterrupt):
                _ORIG_EXCEPTHOOK(exc_type, exc_value, exc_tb)
                return
            try:
                get_logger("crash").error(
                    "Unhandled exception",
                    exc_info=(exc_type, exc_value, exc_tb),
                )
                flush_logging()
            except Exception:
                pass
            _ORIG_EXCEPTHOOK(exc_type, exc_value, exc_tb)

        sys.excepthook = _crash_excepthook
        _CRASH_HOOK_INSTALLED = True
