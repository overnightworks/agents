"""The pods of the real-Redis suites: a host process on its own port against one Redis, started,
waited for and killed by a test. ``tests/support/real_redis_pod.py`` is the host each one runs."""

from __future__ import annotations

import signal
import socket
import subprocess
import sys
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from pathlib import Path

from agents.mcp_server.redis_place_store import CLAIM_FOR
from agents.member import LEASE_SECONDS
from tests.support.waiting import wait_until

REPOSITORY = Path(__file__).resolve().parents[2]
PREFIX = "notes"
POD_A_USER = "pod-a"
POD_A_PASSWORD = "pod-a-secret"
WAIT_SECONDS = 20


@dataclass(frozen=True)
class Spans:
    """The lease span and the claim span, in seconds, a pod's store runs on."""

    lease: float = LEASE_SECONDS
    claim: float = CLAIM_FOR.total_seconds()


@dataclass
class Pod:
    process: subprocess.Popen[bytes]
    url: str
    log: Path

    def kill(self) -> None:
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()

    def stop(self) -> int:
        """SIGTERM and the exit status, which is the signal itself once uvicorn shut down in order;
        a pod that does not leave is killed and fails the test."""
        self.process.send_signal(signal.SIGTERM)
        try:
            return self.process.wait(timeout=WAIT_SECONDS)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
            raise


def as_user(redis_url: str, user: str, password: str) -> str:
    scheme, address = redis_url.split("://", 1)
    return f"{scheme}://{user}:{password}@{address}"


def started(tmp_path: Path, redis_url: str, spans: Spans = Spans()) -> Pod:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    log = tmp_path / f"pod-{port}.log"
    with log.open("wb") as output:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "tests.support.real_redis_pod",
                str(port),
                redis_url,
                PREFIX,
                str(spans.lease),
                str(spans.claim),
            ],
            cwd=REPOSITORY,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
    pod = Pod(process, f"http://127.0.0.1:{port}", log)
    with ExitStack() as killed_unless_ready:
        killed_unless_ready.callback(pod.kill)

        def listening() -> bool:
            assert process.poll() is None, log.read_text()
            with suppress(OSError), socket.create_connection(("127.0.0.1", port), timeout=1):
                return True
            return False

        try:
            wait_until(listening, seconds=WAIT_SECONDS)
        except AssertionError as never_listened:
            raise AssertionError(
                f"the pod on port {port} was not ready: {log.read_text()}"
            ) from never_listened
        killed_unless_ready.pop_all()
        return pod
