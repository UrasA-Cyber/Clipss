from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import TextIO

from .config import settings


log = logging.getLogger("clipss.stdio")


def _usable(stream: TextIO | None) -> bool:
    if stream is None:
        return False
    try:
        stream.write("")
        stream.flush()
        return True
    except (OSError, ValueError):
        return False


def _utf8(stream: TextIO | None) -> None:
    """Windows konsolu cp1252 olabilir; Türkçe karakterlerde çökmemesi için."""
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, OSError, ValueError):
        pass


def ensure_stdio() -> None:
    """Rebind stdout/stderr when the launching terminal is gone.

    yt-dlp prints its progress line even with ``quiet`` enabled. If the server
    was started from a terminal that has since been closed, that write raises
    ``OSError: [Errno 5] Input/output error`` and aborts the download before a
    single byte reaches disk. Pointing the streams at a log file keeps
    background jobs working.
    """
    _utf8(sys.stdout)
    _utf8(sys.stderr)

    if _usable(sys.stdout) and _usable(sys.stderr):
        return

    log_dir = Path(settings.storage_dir) / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        log_dir = None  # type: ignore[assignment]

    for name in ("stdout", "stderr"):
        if _usable(getattr(sys, name, None)):
            continue
        replacement: TextIO
        try:
            if log_dir is None:
                raise OSError("log dizini yok")
            replacement = open(  # noqa: SIM115 - lives for the process lifetime
                log_dir / f"server.{name}.log",
                "a",
                buffering=1,
                encoding="utf-8",
                errors="replace",
            )
        except OSError:
            replacement = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        setattr(sys, name, replacement)
        log.warning("%s akışı bozuktu; %s yönlendirildi.", name, getattr(replacement, "name", os.devnull))
