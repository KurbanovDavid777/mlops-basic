"""Check the configuration of HW11 in its own namespace; write the results to a file.

Docker and the cluster have to run, and the images ``blob-serve:base`` of HW8 and
``blob-model:2.0.0`` of HW11 have to be built. The namespace is deleted at the end.
"""

import argparse
import json
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from mlops_hw12 import cluster

HW11 = Path(__file__).resolve().parents[3] / "hw11"
NAMESPACE = "hw12-check"
SERVICE_IMAGE = "blob-serve:base"
MODEL_IMAGE = "blob-model:2.0.0"
LABEL = "app=serve"
MODEL_FILE = "/models/model.onnx"
IMAGE_MODEL_FILE = "/model/model.onnx"


@dataclass
class Check:
    """One check of the run: what was found, and whether it is what HW11 promises."""

    name: str
    passed: bool
    detail: str


class Failure(Exception):
    """The cluster answered something else than expected."""


class Abort(Exception):
    """A call to the cluster failed, so the checks after it cannot run."""


class Report:
    """The checks of one run: printed as they finish and written to a JSON file."""

    def __init__(self, namespace: str) -> None:
        self.namespace = namespace
        self.checks: list[Check] = []
        self.error = ""
        self.started = time.monotonic()

    def run(self, name: str, check: Callable[[], str]) -> None:
        """Run one check: its detail is what it returns, or the error it raises."""
        try:
            passed, detail = True, check()
        except Failure as error:
            passed, detail = False, str(error)
        except (RuntimeError, subprocess.TimeoutExpired) as error:
            self.add(name, False, f"error: {error}")
            raise Abort from error
        self.add(name, passed, detail)

    def add(self, name: str, passed: bool, detail: str) -> None:
        self.checks.append(Check(name, passed, detail))
        print(f"{name:<48} {'ok' if passed else 'FAILED'}   {detail}", flush=True)

    def passed(self) -> bool:
        return not self.error and all(check.passed for check in self.checks)

    def write(self, path: Path, finished: bool) -> None:
        """Write the results of the run to ``path``."""
        report = {
            "homework": "hw12",
            "date": datetime.now(UTC).isoformat(timespec="seconds"),
            "namespace": self.namespace,
            "cluster": cluster_info(),
            "images": {"service": SERVICE_IMAGE, "model": MODEL_IMAGE},
            "checks": [asdict(check) for check in self.checks],
            "error": self.error,
            "namespace_deleted": finished,
            "passed": self.passed() and finished,
            "duration_seconds": round(time.monotonic() - self.started),
        }
        path.write_text(json.dumps(report, indent=2) + "\n")


def in_namespace(text: str, namespace: str) -> str:
    """The rendered manifests of HW11 with every object moved into ``namespace``.

    The Namespace object is left out: the check creates the namespace itself and
    deletes it with everything in it.
    """
    kept = []
    for document in yaml.safe_load_all(text):
        if document["kind"] == "Namespace":
            continue
        document["metadata"]["namespace"] = namespace
        kept.append(document)
    return yaml.safe_dump_all(kept, sort_keys=False)


def request(
    port: int, path: str, body: dict[str, Any] | None = None, api_key: str = ""
) -> tuple[int, str]:
    """Status and body of a request to the service on the local port."""
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["X-API-Key"] = api_key
    data = json.dumps(body).encode() if body is not None else None
    url = f"http://127.0.0.1:{port}{path}"
    try:
        with urllib.request.urlopen(
            urllib.request.Request(url, data=data, headers=headers), timeout=10
        ) as answer:
            return answer.status, answer.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


def wait_until[T](
    what: str, condition: Callable[[], T | None], timeout: int = 120
) -> T:
    """Ask ``condition`` every second until it returns a value, at most ``timeout``."""
    deadline = time.monotonic() + timeout
    while (value := condition()) is None:
        if time.monotonic() > deadline:
            raise RuntimeError(f"timed out waiting for {what}")
        time.sleep(1)
    return value


def is_ready(pod: dict[str, Any]) -> bool:
    """Whether the pod reports the condition ``Ready``."""
    conditions = pod["status"].get("conditions", [])
    return any(c["type"] == "Ready" and c["status"] == "True" for c in conditions)


def docker(*args: str) -> str:
    """Run ``docker`` and return its output; a failed call raises its error text."""
    result = subprocess.run(
        ["docker", *args], capture_output=True, text=True, timeout=120
    )
    if result.returncode:
        raise RuntimeError(f"docker {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result.stdout


def require_images() -> None:
    """Refuse to start when an image is missing or the cluster does not answer."""
    missing = [
        image
        for image in (SERVICE_IMAGE, MODEL_IMAGE)
        if subprocess.run(
            ["docker", "image", "inspect", image], capture_output=True
        ).returncode
    ]
    if missing:
        raise SystemExit(
            f"images not found: {', '.join(missing)}. "
            "Build them as written in hw8/README.md and hw11/README.md."
        )
    try:
        cluster.run("get", "nodes", "--request-timeout=10s")
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        raise SystemExit(f"the cluster does not answer: {error}") from None


def cluster_info() -> dict[str, str]:
    """The context and the version of the cluster that ran the check."""
    version = json.loads(cluster.run("version", "-o", "json"))["serverVersion"]
    return {
        "context": cluster.run("config", "current-context").strip(),
        "version": version["gitVersion"],
    }


def remove_namespace(namespace: str) -> None:
    """Delete the namespace with everything in it, if it exists."""
    exists = cluster.run(
        "get", "namespace", namespace, "--ignore-not-found", "-o", "name"
    )
    if exists.strip():
        cluster.run("delete", "namespace", namespace, "--timeout=180s")


class Checker:
    """The checks of one run, in the namespace of that run."""

    def __init__(self, namespace: str, key: str, report: Report) -> None:
        self.namespace = namespace
        self.key = key
        self.report = report
        self.pods_before_secret: set[str] = set()

    def run(self) -> None:
        self.report.run("pods wait for the Secret", self.wait_for_secret)
        self.report.run("the same pods start once it exists", self.start_after_secret)
        self.report.run("the service answers on its name", self.health)
        self.report.run("a request without the key gets 401", self.refuse_without_key)
        self.report.run("a request with the key gets 200", self.accept_with_key)
        self.report.run(
            "the key is a file, not an environment variable", self.key_in_file
        )
        self.report.run(
            "MAX_BATCH from the ConfigMap limits a request", self.limit_batch
        )
        self.report.run("the PVC and the model survive the pods", self.volume_survives)
        self.report.run("the quota stops the fifth pod", self.quota_stops)

    # Helpers

    def rollout(self) -> None:
        """Wait until the Deployment has rolled out completely."""
        cluster.run(
            "rollout",
            "status",
            "deployment/serve",
            "--timeout=180s",
            namespace=self.namespace,
        )

    def pods(self) -> list[dict[str, Any]]:
        return cluster.objects("get", "pods", "-l", LABEL, namespace=self.namespace)

    def ready(self) -> int:
        """The number of pods of the Deployment that are ready."""
        return sum(is_ready(pod) for pod in self.pods())

    def event(self, reason: str, fragment: str) -> dict[str, Any] | None:
        """The first event with the reason whose message holds the fragment."""
        found = cluster.objects(
            "get",
            "events",
            "--field-selector",
            f"reason={reason}",
            namespace=self.namespace,
        )
        return next(
            (item for item in found if fragment in item.get("message", "")), None
        )

    def exec(self, *command: str) -> str:
        """Run a command in the first pod of the Deployment."""
        return cluster.run(
            "exec", "deployment/serve", "--", *command, namespace=self.namespace
        )

    def post(self, rows: int, api_key: str = "") -> tuple[int, str]:
        """A prediction request with ``rows`` rows to the Service."""
        body = {"features": [[float(row)] * 8 for row in range(rows)]}
        with cluster.service_port(self.namespace) as port:
            return request(port, "/predict", body, api_key=api_key)

    def volume_state(self) -> tuple[str, str]:
        """The UID of the claim and the SHA-256 of the model file in the volume."""
        claim = cluster.objects("get", "pvc", "model", namespace=self.namespace)[0]
        digest = self.exec("sha256sum", MODEL_FILE).split()[0]
        return claim["metadata"]["uid"], digest

    # Checks

    def wait_for_secret(self) -> str:
        """Apply HW11 without its Secret: the pods are created and cannot start."""
        manifests = in_namespace(cluster.run("kustomize", str(HW11)), self.namespace)
        cluster.run("apply", "-f", "-", namespace=self.namespace, stdin=manifests)
        event = wait_until(
            "the FailedMount event",
            lambda: self.event("FailedMount", 'secret "serve-secret" not found'),
            timeout=60,
        )
        pods = self.pods()
        self.pods_before_secret = {pod["metadata"]["uid"] for pod in pods}
        if not pods or any(is_ready(pod) for pod in pods):
            raise Failure(f"{len(self.pods_before_secret)} pods, {self.ready()} ready")
        return f"{len(pods)} pods not ready: {event['message']}"

    def start_after_secret(self) -> str:
        """Create the Secret with the generated key: the same pods start."""
        cluster.run(
            "create",
            "secret",
            "generic",
            "serve-secret",
            "--from-file=api-key=/dev/stdin",
            namespace=self.namespace,
            stdin=self.key,
        )
        self.rollout()
        after = {pod["metadata"]["uid"] for pod in self.pods()}
        if after != self.pods_before_secret:
            raise Failure(
                f"pods were recreated: {sorted(after ^ self.pods_before_secret)}"
            )
        return f"{self.ready()} of {len(after)} pods ready, none recreated"

    def health(self) -> str:
        with cluster.service_port(self.namespace) as port:
            status, body = request(port, "/health")
        if status != 200 or '"status":"ok"' not in body:
            raise Failure(f"got {status} {body}")
        return f"GET /health -> {status} {body}"

    def refuse_without_key(self) -> str:
        status, body = self.post(2)
        if status != 401:
            raise Failure(f"got {status} {body}")
        return f"POST /predict with two rows, no key -> {status} {body}"

    def accept_with_key(self) -> str:
        status, body = self.post(2, api_key=self.key)
        if status != 200 or len(json.loads(body)["classes"]) != 2:
            raise Failure(f"got {status} {body}")
        return f"POST /predict with two rows and the key -> {status} {body}"

    def key_in_file(self) -> str:
        environment = self.exec("printenv")
        mounted = self.exec("cat", "/etc/serve/secrets/api-key").strip()
        if mounted != self.key or self.key in environment:
            raise Failure(
                f"the file holds the key: {mounted == self.key}, "
                f"the environment holds it: {self.key in environment}"
            )
        return "/etc/serve/secrets/api-key holds the key, the environment does not"

    def limit_batch(self) -> str:
        """Change MAX_BATCH in the ConfigMap and restart the pods to read it."""
        cluster.run(
            "patch",
            "configmap",
            "serve-config",
            "-p",
            '{"data": {"MAX_BATCH": "1"}}',
            namespace=self.namespace,
        )
        cluster.run("rollout", "restart", "deployment/serve", namespace=self.namespace)
        self.rollout()
        max_batch = self.exec("printenv", "MAX_BATCH").strip()
        refused, accepted = (
            self.post(2, api_key=self.key),
            self.post(1, api_key=self.key),
        )
        if max_batch != "1" or refused[0] != 413 or accepted[0] != 200:
            raise Failure(
                f"MAX_BATCH={max_batch}, two rows -> {refused[0]}, "
                f"one row -> {accepted[0]}"
            )
        two_rows, one_row = (f"{status} {body}" for status, body in (refused, accepted))
        return (
            f"MAX_BATCH={max_batch} in the pod; two rows -> {two_rows}, "
            f"one row -> {one_row}"
        )

    def volume_survives(self) -> str:
        """Delete the pods: the claim keeps its UID and the volume the model file."""
        before = self.volume_state()
        cluster.run(
            "delete", "pod", "-l", LABEL, "--wait=false", namespace=self.namespace
        )
        self.rollout()
        after = self.volume_state()
        if before != after:
            raise Failure(f"before {before}, after {after}")
        digest = docker(
            "run", "--rm", MODEL_IMAGE, "sha256sum", IMAGE_MODEL_FILE
        ).split()[0]
        if after[1] != digest:
            raise Failure(f"the volume holds {after[1]}, the model image {digest}")
        return (
            f"{self.ready()} new pods on the PVC {after[0][:13]}...; "
            f"the model {after[1][:16]}... before and after, as in {MODEL_IMAGE}"
        )

    def quota_stops(self) -> str:
        cluster.run(
            "scale", "deployment/serve", "--replicas=5", namespace=self.namespace
        )
        try:
            event = wait_until(
                "the FailedCreate event",
                lambda: self.event("FailedCreate", "exceeded quota"),
            )
            wait_until(
                "four ready pods", lambda: self.ready() if self.ready() == 4 else None
            )
        finally:
            cluster.run(
                "scale", "deployment/serve", "--replicas=2", namespace=self.namespace
            )
            self.rollout()
        quota = cluster.objects(
            "get", "quota", "mlops-quota", namespace=self.namespace
        )[0]
        used = quota["status"]["used"]
        return (
            f"4 of 5 pods ready, limits.cpu {used['limits.cpu']} of 2 used; "
            f"event: {event['message'].split('forbidden: ')[-1]}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the configuration of HW11.")
    parser.add_argument(
        "--namespace",
        default=NAMESPACE,
        help="created for the check and deleted after it",
    )
    parser.add_argument(
        "--output", type=Path, default=Path(__file__).resolve().parents[2] / "hw12.json"
    )
    args = parser.parse_args()
    require_images()

    report = Report(args.namespace)
    started = time.monotonic()
    try:
        remove_namespace(args.namespace)  # a leftover of an interrupted check
        cluster.run("create", "namespace", args.namespace)
        Checker(args.namespace, secrets.token_urlsafe(24), report).run()
    except Abort:
        report.error = "the check stopped after the failed call above"
    finally:
        try:
            remove_namespace(args.namespace)
            finished = True
        except (RuntimeError, subprocess.TimeoutExpired) as error:
            report.add("the namespace is deleted", False, str(error))
            finished = False
    report.write(args.output, finished)

    failed = sum(not check.passed for check in report.checks)
    seconds = round(time.monotonic() - started)
    passed = len(report.checks) - failed
    print(f"{passed} of {len(report.checks)} checks passed, {seconds} s")
    print(f"results: {args.output}")
    return 0 if report.passed() else 1


if __name__ == "__main__":
    sys.exit(main())
