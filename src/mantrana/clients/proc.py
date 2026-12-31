"""Child-process safety helpers shared by the forge-agent clients."""

import os
import re
import signal
from contextlib import suppress

_SECRET = re.compile(
    r"(?i)(?:bearer\s+\S+"  # Authorization: Bearer <token>
    r"|sk-[A-Za-z0-9_-]{6,}"  # sk-... API keys
    r"|\b(?:api[_-]?key|access[_-]?token|token|secret|password|passwd)\b\s*[:=]\s*\S+)"
)


def kill_tree(proc: object) -> None:
    """Kill the child and everything it started.

    forge-agent launches a browser as a descendant: `proc.kill()` signals only
    the direct child and leaves Chromium reparented to PID 1. The clients start
    the child in its own session (`start_new_session=True`), so its process
    group is the tree to kill.
    """
    pid = getattr(proc, "pid", None)
    if pid is None or getattr(proc, "returncode", None) is not None:
        return
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
        return
    except (ProcessLookupError, PermissionError):
        pass
    with suppress(ProcessLookupError):
        proc.kill()  # type: ignore[attr-defined]


def redact(text: str, limit: int = 200) -> str:
    """One line, secrets masked, truncated — safe to put in an error message."""
    flat = " ".join(str(text).split())
    masked = _SECRET.sub("[redacted]", flat)
    return masked if len(masked) <= limit else masked[: limit - 1] + "…"
