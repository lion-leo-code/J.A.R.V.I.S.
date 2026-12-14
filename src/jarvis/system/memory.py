"""keeping jarvis small while it waits in the tray. `trim` gives back memory python is not using
and, on windows, asks the system to take back pages jarvis does not need right now (they come back
on demand). the working set then drops to a fraction of what it was after a window was open."""

from __future__ import annotations

import gc
import sys

import psutil


def rss_mb() -> float:
    return psutil.Process().memory_info().rss / (1024 * 1024)


def trim() -> float:
    """collect garbage and trim the working set. returns the memory in use afterwards, in mb."""
    gc.collect()
    if sys.platform == "win32":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            kernel32.GetCurrentProcess.restype = ctypes.c_void_p
            kernel32.SetProcessWorkingSetSize.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t]
            kernel32.SetProcessWorkingSetSize(kernel32.GetCurrentProcess(), ctypes.c_size_t(-1), ctypes.c_size_t(-1))
        except (OSError, AttributeError):
            pass  # trimming is a courtesy; jarvis works the same without it
    return rss_mb()
