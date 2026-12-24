"""Who is waiting for the face engine (docs/system/face-verification.md §3).

The engine takes a few jobs at once and the rest wait in line, first come first served. This
module only watches that line, so a waiting student can be told where they are in it. It lives in
memory: every server process has its own engine, its own line and its own answer.
"""
from __future__ import annotations

import contextlib
import itertools
import math
import time
from typing import Any, Callable, Iterator, Optional

from app.core.config import settings

_SMOOTHING = 0.2  # weight of the newest job in the running average

_jobs: dict[int, "Job"] = {}  # in line order
_ids = itertools.count()
_seconds_per_frame: Optional[float] = None  # one worker's time; None until a job has finished


class Job:
    """One engine call, from joining the line to its result."""

    def __init__(self, frames: int, owner: Optional[int]):
        self.frames = max(1, frames)
        self.owner = owner
        self.started = False

    def run(self, func: Callable[[], Any]) -> Any:
        """Runs in the worker thread, once it is this job's turn."""
        global _seconds_per_frame
        self.started = True
        begin = time.monotonic()
        result = func()
        spent = (time.monotonic() - begin) / self.frames
        before = _seconds_per_frame
        _seconds_per_frame = spent if before is None else before + _SMOOTHING * (spent - before)
        return result


@contextlib.contextmanager
def join(frames: int, owner: Optional[int] = None) -> Iterator[Job]:
    """Take a place at the end of the line; ``owner`` is the student id that may ask about it."""
    key, job = next(_ids), Job(frames, owner)
    _jobs[key] = job
    try:
        yield job
    finally:
        _jobs.pop(key, None)


def progress(owner: int) -> dict[str, Any]:
    """``{state, ahead, estimated_seconds}``. ``state``: ``idle`` (nothing in line), ``waiting`` or
    ``checking``. ``ahead`` counts the jobs that must start first."""
    ahead = frames = 0
    for job in list(_jobs.values()):
        frames += job.frames
        if job.owner == owner:
            if job.started:
                return {"state": "checking", "ahead": 0, "estimated_seconds": None}
            pace = _seconds_per_frame
            left = None if pace is None else math.ceil(frames * pace / max(1, int(settings.face_max_concurrency)))
            return {"state": "waiting", "ahead": ahead, "estimated_seconds": left}
        if not job.started:
            ahead += 1
    return {"state": "idle", "ahead": 0, "estimated_seconds": None}
