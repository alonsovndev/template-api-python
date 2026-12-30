"""Application logging; never serialize exception messages or request payloads."""

import json
import logging
import sys
import traceback
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path

from app.config import Settings

request_id_context: ContextVar[str | None] = ContextVar("request_id", default=None)


class ApplicationFormatter(logging.Formatter):
    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings

    def format(self, record: logging.LogRecord) -> str:
        fields: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "service": self.settings.app.name,
            "environment": self.settings.environment,
            "version": self.settings.app.version,
            "logger": record.name,
            "event": record.getMessage(),
            "requestId": request_id_context.get(),
        }
        for name in ("method", "status", "duration_ms"):
            if hasattr(record, name):
                fields[name] = getattr(record, name)
        if record.exc_info and record.exc_info[0] is not None:
            # Preserve diagnostic stack locations without exception text, source lines or locals.
            fields["exception_type"] = record.exc_info[0].__name__
            fields["stack_trace"] = [
                f"{Path(frame.filename).name}:{frame.lineno} in {frame.name}"
                for frame in traceback.extract_tb(record.exc_info[2])
            ]
        if self.settings.environment in {"local", "test"}:
            return " ".join(f"{key}={value}" for key, value in fields.items())
        return json.dumps(fields, ensure_ascii=True)


def configure_logging(settings: Settings) -> None:
    # Own only the application namespace; do not reconfigure root or third-party loggers.
    logger = logging.getLogger("app")
    handler = next((h for h in logger.handlers if h.name == "template-api-application"), None)
    if handler is None:
        handler = logging.StreamHandler()
        handler.name = "template-api-application"
        logger.addHandler(handler)
    if isinstance(handler, logging.StreamHandler):
        handler.stream = sys.stderr
    handler.setFormatter(ApplicationFormatter(settings))
    logger.setLevel(settings.logging.level)
    logger.propagate = False
