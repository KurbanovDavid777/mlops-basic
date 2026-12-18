"""``kubectl`` for the check: every call with a timeout, the Service on a local port."""

import json
import selectors
import socket
import subprocess
import time
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

TIMEOUT = 180  # a rollout of the service takes about ten seconds


def run(
    *args: str,
    namespace: str | None = None,
    timeout: int = TIMEOUT,
    stdin: str | None = None,
) -> str:
    """Run ``kubectl`` and return its output; a failed call raises its error text."""
    command = ["kubectl", *([f"--namespace={namespace}"] if namespace else []), *args]
    result = subprocess.run(
        command, input=stdin, capture_output=True, text=True, timeout=timeout
    )
    if result.returncode:
        raise RuntimeError(f"kubectl {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result.stdout


def objects(*args: str, namespace: str | None = None) -> list[dict[str, Any]]:
    """The objects that ``kubectl get`` returns: a list, or one object by name."""
    listed = json.loads(run(*args, "-o", "json", namespace=namespace))
    return listed.get("items", [listed])


def free_port() -> int:
    """A local TCP port that is free right now."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@contextmanager
def service_port(namespace: str, service: str = "serve") -> Generator[int]:
    """The Service ``service`` of the namespace on a local port, while the block runs.

    A port-forward belongs to one pod, so every block gets a new one: after a rollout
    the old tunnel would still lead to a pod that is gone.
    """
    port = free_port()
    forward = subprocess.Popen(
        [
            "kubectl",
            f"--namespace={namespace}",
            "port-forward",
            f"service/{service}",
            f"{port}:80",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    assert forward.stdout is not None
    try:
        deadline = time.monotonic() + 30
        with selectors.DefaultSelector() as ready:
            ready.register(forward.stdout, selectors.EVENT_READ)
            while True:
                line = ""
                if ready.select(timeout=max(0, deadline - time.monotonic())):
                    line = forward.stdout.readline()
                if f"127.0.0.1:{port}" in line:
                    break
                if forward.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(
                        f"port-forward did not start:\n{line or 'no output'}"
                    )
        yield port
    finally:
        forward.terminate()
        forward.wait(timeout=10)
