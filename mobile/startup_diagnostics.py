"""Early startup diagnostics for the IPSGM Android application.

This module deliberately uses only the Python standard library so it can be
loaded before Kivy and the rest of the application.
"""
from __future__ import annotations

import faulthandler
import logging
import os
import sys
import tempfile
import threading
import traceback
from pathlib import Path
from types import TracebackType
from typing import Type

_LOGGER = logging.getLogger("ipsgm.startup")
_LOG_FILE: Path | None = None
_FILE_HANDLER: logging.FileHandler | None = None
_FAULT_HANDLER_FILE = None


def configure_diagnostics(data_dir: str | os.PathLike[str] | None = None) -> Path:
    """Write startup and fatal-error diagnostics to app-private storage."""
    global _LOG_FILE, _FILE_HANDLER, _FAULT_HANDLER_FILE

    if data_dir is not None:
        base = Path(data_dir)
    else:
        # This fallback is used only if app construction itself fails.
        android_private = os.environ.get("ANDROID_PRIVATE")
        base = Path(android_private) if android_private else Path(tempfile.gettempdir()) / "ipsgm"

    log_dir = base / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "startup.log"

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if _FILE_HANDLER is not None:
        root.removeHandler(_FILE_HANDLER)
        _FILE_HANDLER.close()

    handler = logging.FileHandler(log_path, mode="a", encoding="utf-8")
    handler.setLevel(logging.INFO)
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s"
    ))
    root.addHandler(handler)

    _FILE_HANDLER = handler
    _LOG_FILE = log_path

    # Keep the descriptor open: faulthandler must be able to write even when
    # Python cannot execute its normal exception handlers.
    if _FAULT_HANDLER_FILE is not None:
        try:
            _FAULT_HANDLER_FILE.close()
        except OSError:
            pass
    _FAULT_HANDLER_FILE = log_path.open("a", encoding="utf-8")
    try:
        faulthandler.enable(file=_FAULT_HANDLER_FILE, all_threads=True)
    except (RuntimeError, OSError, ValueError):
        _LOGGER.exception("Could not enable faulthandler")

    _LOGGER.info("IPSGM startup diagnostics initialized")
    _LOGGER.info("Diagnostic log: %s", log_path)
    return log_path


def log_uncaught_exception(
    exc_type: Type[BaseException],
    exc_value: BaseException,
    exc_traceback: TracebackType | None,
) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
        return
    _LOGGER.critical(
        "Uncaught exception",
        exc_info=(exc_type, exc_value, exc_traceback),
    )
    if _FILE_HANDLER is not None:
        _FILE_HANDLER.flush()


def install_exception_hooks() -> None:
    """Capture uncaught Python exceptions, worker-thread errors and shutdown errors."""
    sys.excepthook = log_uncaught_exception

    if hasattr(threading, "excepthook"):
        def thread_exception(args: threading.ExceptHookArgs) -> None:
            _LOGGER.critical(
                "Uncaught exception in thread %s",
                args.thread.name if args.thread else "<unknown>",
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
            )
            if _FILE_HANDLER is not None:
                _FILE_HANDLER.flush()
        threading.excepthook = thread_exception

    if hasattr(sys, "unraisablehook"):
        def unraisable_exception(args) -> None:
            _LOGGER.error(
                "Unraisable exception: %s",
                args.err_msg or "unknown",
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
            )
            if _FILE_HANDLER is not None:
                _FILE_HANDLER.flush()
        sys.unraisablehook = unraisable_exception


def get_diagnostic_log_path() -> Path | None:
    return _LOG_FILE
