"""Regression tests for bounded external-command execution."""
import sys
import time
from typing import cast
import subprocess

from app import dsh_home, nvsmi


def test_nvsmi_run_reads_output_without_a_pipe():
    result = nvsmi.run([sys.executable, "-c", "print('gpu-ok')"], timeout=2)
    assert result is not None
    assert result.returncode == 0
    assert result.stdout.strip() == "gpu-ok"


def test_nvsmi_timeout_kills_and_backs_off():
    nvsmi._retry_at = 0.0
    try:
        started = time.monotonic()
        result = nvsmi.run(
            [sys.executable, "-c", "import time; time.sleep(30)"], timeout=0.05)
        assert result is None
        assert time.monotonic() - started < 2
        # A wedged driver must not be queried again during the backoff window.
        assert nvsmi.run([sys.executable, "-c", "print('no')"], timeout=1) is None
    finally:
        nvsmi._retry_at = 0.0


def test_dsh_reap_does_not_wait_for_an_unkillable_child():
    class Stuck:
        def __init__(self):
            self.stdout = self

        def close(self):
            pass

        def poll(self):
            return None

        def kill(self):
            pass

        def wait(self):
            raise AssertionError("wait() must not be called for a stuck child")

    started = time.monotonic()
    dsh_home._reap(cast(subprocess.Popen, Stuck()))
    assert time.monotonic() - started < 1
