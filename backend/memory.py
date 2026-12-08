"""Keeping the server inside Render's free tier (512 MB), and showing how it is doing.

`status()` is reported by /api/meta: which commit is running, since when, and how much memory the
process holds now and at most since it started (Linux only; None elsewhere). A start time that keeps
changing means the service is being restarted, usually for running out of memory.
"""
from __future__ import annotations

import ctypes
import gc
import os
import sys
import time
from datetime import datetime, timezone

STARTED = time.time()
STARTED_AT = datetime.now(timezone.utc).isoformat(timespec="seconds")
M_ARENA_MAX = -8  # glibc mallopt option


def _libc():
    if not sys.platform.startswith("linux"):
        return None
    try:
        return ctypes.CDLL("libc.so.6")
    except OSError:
        return None


def limit_malloc_arenas(arenas: int = 2) -> None:
    """glibc gives each thread that allocates its own memory arena, up to 8 per core, and rarely hands
    them back, so a server whose requests run in a pool of threads keeps growing. Two are plenty here."""
    libc = _libc()
    if libc is not None:
        libc.mallopt(M_ARENA_MAX, arenas)


def trim() -> None:
    """Collect garbage and hand freed memory back to the system (start-up leaves a lot behind)."""
    gc.collect()
    libc = _libc()
    if libc is not None:
        libc.malloc_trim(0)


def _proc_status() -> dict[str, float]:
    out = {}
    try:
        with open("/proc/self/status", encoding="ascii") as f:
            for line in f:
                key, _, value = line.partition(":")
                if key in ("VmRSS", "VmHWM"):
                    out[key] = round(int(value.split()[0]) / 1024, 1)  # kB -> MB
    except OSError:
        pass
    return out


def status() -> dict:
    mem = _proc_status()
    return {
        "commit": (os.environ.get("RENDER_GIT_COMMIT") or "")[:7] or None,
        "started_at": STARTED_AT,
        "uptime_s": int(time.time() - STARTED),
        "memory_mb": mem.get("VmRSS"),
        "peak_memory_mb": mem.get("VmHWM"),
    }
