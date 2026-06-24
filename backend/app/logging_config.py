"""Logging setup for the voice expense backend.

This config sends logs to both stdout and a rotating file under backend/logs/
so request flow and DB writes can be traced after the process exits.
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path


def configure_logging() -> None:
    root = logging.getLogger()
    if getattr(root, "_voice_tracker_logging_configured", False):
        return

    backend_root = Path(__file__).resolve().parents[1]
    logs_dir = backend_root / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)

    root.setLevel(logging.INFO)
    root.addHandler(console_handler)
    try:
        file_handler = RotatingFileHandler(
            logs_dir / "voice_backend.log",
            maxBytes=1_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setLevel(logging.INFO)
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError:
        # Some workspace copies are read-only for log files; keep the backend
        # usable by falling back to console-only logging.
        pass

    # Keep third-party transport noise out of the normal info stream so the
    # request lifecycle logs are easier to read.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("asyncio").setLevel(logging.WARNING)

    root._voice_tracker_logging_configured = True  # type: ignore[attr-defined]
