"""Structured (JSON) logging configuration.

Plain-text logs are fine for a human reading a terminal, but production
systems need logs that a machine (log aggregator, alerting rule) can parse
reliably. Emitting one JSON object per line gets us that for free without
adding a logging framework dependency.
"""

import logging
import sys
from datetime import UTC, datetime
from typing import Any

RESERVED_LOG_RECORD_ATTRS = frozenset(logging.LogRecord("", 0, "", 0, "", None, None).__dict__)


class JsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        import json

        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        # Include any "extra" fields the caller attached (e.g. request_id,
        # status_code, duration_ms) without hardcoding their names here.
        for key, value in record.__dict__.items():
            if key not in RESERVED_LOG_RECORD_ATTRS and key not in payload:
                payload[key] = value

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, default=str)


def configure_logging(log_level: str = "INFO") -> None:
    """Configure the root logger to emit structured JSON to stdout.

    Called once at application startup. Using the root logger (rather than
    per-module handlers) keeps this a single place to change log shape,
    destination, or level for the whole application.
    """
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # Avoid duplicate handlers if configure_logging is called more than once
    # (e.g. once by the app, once by a test fixture).
    root_logger.handlers.clear()

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root_logger.addHandler(handler)

    # Uvicorn's own loggers are noisy and duplicate what our request logging
    # middleware already reports; quiet its access logger specifically.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
