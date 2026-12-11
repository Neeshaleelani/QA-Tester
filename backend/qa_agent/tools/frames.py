"""A small in-memory buffer of browser screenshots, so the UI can show the test live.

Frames are NOT saved to the database: they are only for watching a run happen, they are
JPEGs of a few tens of KB each, and only the newest few per run (and the newest few runs)
are kept. Nothing here affects a test's result.
"""

import base64
import threading
import time
from collections import OrderedDict
from typing import Any


class FrameStore:
    def __init__(self, per_run: int = 40, max_runs: int = 4) -> None:
        self._per_run = per_run
        self._max_runs = max_runs
        self._runs: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
        self._next: dict[str, int] = {}
        self._lock = threading.Lock()

    def add(self, run_id: str, jpeg: bytes, **info: Any) -> int:
        with self._lock:
            frames = self._runs.setdefault(run_id, [])
            seq = self._next.get(run_id, 0) + 1
            self._next[run_id] = seq
            frames.append(
                {
                    "seq": seq,
                    "at": time.time(),
                    "image": base64.b64encode(jpeg).decode("ascii"),
                    **info,
                }
            )
            del frames[: -self._per_run]
            while len(self._runs) > self._max_runs:
                old, _ = self._runs.popitem(last=False)
                self._next.pop(old, None)
        return seq

    def since(self, run_id: str, after: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            return [f for f in self._runs.get(run_id, []) if f["seq"] > after]


FRAMES = FrameStore()
