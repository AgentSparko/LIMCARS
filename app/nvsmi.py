"""Bounded nvidia-smi queries for the hardware and discovery samplers.

A plain subprocess.run(timeout=...) can still block after killing a child that
is stuck in the kernel: communicate()/wait() may wait forever for its pipes or
for the child to leave D state.  These queries therefore use a temporary file
instead of a pipe, poll to a deadline, kill the child's process group, and never
wait indefinitely for an unkillable child.  A timed-out driver gets a short
backoff so the samplers do not keep spawning doomed processes.
"""
from __future__ import annotations

import os
import signal
import subprocess
import tempfile
import threading
import time

_BACKOFF_S = 30.0
_lock = threading.Lock()
_retry_at = 0.0


def _backoff() -> None:
    global _retry_at
    with _lock:
        _retry_at = time.monotonic() + _BACKOFF_S


def _ready() -> bool:
    with _lock:
        return time.monotonic() >= _retry_at


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            proc.kill()
        else:
            # start_new_session=True makes the child a process-group leader.
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        pass


def _reap_bounded(proc: subprocess.Popen) -> None:
    """Reap if possible, but never wait on a child stuck in D state."""
    deadline = time.monotonic() + 0.2
    while proc.poll() is None and time.monotonic() < deadline:
        time.sleep(0.02)


def run(argv: list[str], timeout: float) -> subprocess.CompletedProcess | None:
    """Run one fixed-argv query, returning None on timeout/backoff/OS error.

    stdout and stderr are combined in a file, so there is no pipe for a wedged
    child to hold open.  The returned object has the same stdout/stderr shape as
    subprocess.CompletedProcess for the existing CSV readers.
    """
    if not _ready():
        return None
    try:
        with tempfile.TemporaryFile() as out:
            if os.name == "nt":
                proc = subprocess.Popen(
                    argv, stdin=subprocess.DEVNULL, stdout=out,
                    stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
            else:
                proc = subprocess.Popen(
                    argv, stdin=subprocess.DEVNULL, stdout=out,
                    stderr=subprocess.STDOUT, start_new_session=True)
            deadline = time.monotonic() + max(0.0, float(timeout))
            while proc.poll() is None:
                left = deadline - time.monotonic()
                if left <= 0:
                    _backoff()
                    _kill_group(proc)
                    _reap_bounded(proc)
                    return None
                time.sleep(min(0.05, left))
            out.seek(0)
            text = out.read().decode("utf-8", "replace")
            return subprocess.CompletedProcess(argv, proc.returncode, text, "")
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
