"""Console output helpers that cannot crash background generation workers."""

from __future__ import annotations

import sys
from typing import TextIO


def _encodable_text(value: str, stream: TextIO) -> str:
    """Return ``value`` representable by ``stream`` without losing diagnostics."""
    encoding = getattr(stream, "encoding", None) or "ascii"
    try:
        value.encode(encoding, errors="strict")
        return value
    except (LookupError, UnicodeEncodeError):
        try:
            return value.encode(encoding, errors="backslashreplace").decode(encoding)
        except (LookupError, UnicodeError):
            return value.encode("ascii", errors="backslashreplace").decode("ascii")


def safe_print(*values, sep: str = " ", end: str = "\n", file=None, flush: bool = False) -> None:
    """Print diagnostics without allowing console encoding failures to escape.

    Windows services and older PowerShell hosts can expose a strict cp1252
    stream. Generated explanations legitimately contain Unicode, so diagnostics
    are escaped only when the active stream cannot represent them.
    """
    stream = file or sys.stdout
    text = sep.join(str(value) for value in values) + end
    try:
        stream.write(text)
    except UnicodeEncodeError:
        try:
            stream.write(_encodable_text(text, stream))
        except (OSError, UnicodeError, ValueError):
            return
    except (OSError, ValueError):
        return
    if flush:
        try:
            stream.flush()
        except (OSError, ValueError):
            pass


def configure_utf8_stdio() -> None:
    """Prefer UTF-8 for the server process while retaining safe fallbacks."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="backslashreplace")
            except (OSError, ValueError):
                pass
