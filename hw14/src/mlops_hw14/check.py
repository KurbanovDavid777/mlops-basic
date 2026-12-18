"""Check the Helm chart against the cluster and write the results to a file.

Docker, the cluster and ``helm`` have to be there, and three images have to be built:
``blob-serve:base`` of HW8, ``blob-serve:1.0.0`` of HW10 and ``blob-model:2.0.0`` of
HW11. The release goes into the namespace ``hw14-check`` with a key generated at
every run; the namespace is deleted at the end.
"""

import argparse
import json
import secrets
import shutil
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

from mlops_hw14 import cluster

ROOT = Path(__file__).resolve().parents[3]
CHART = ROOT / "hw14/helm/blob-serve"
TEST_VALUES = ROOT / "hw14/test-values.yaml"
RELEASE = "blob"
NAMESPACE = "hw14-check"
SERVICE = f"{RELEASE}-serve"
PODS = f"app.kubernetes.io/instance={RELEASE}"
MODEL_FILE = "/models/model.onnx"
SERVICE_IMAGE = "blob-serve:base"
MODEL_IMAGE = "blob-model:2.0.0"
OTHER_MODEL_IMAGE = "blob-serve:1.0.0"
KINDS = [
    "ConfigMap",
    "Deployment",
    "LimitRange",
    "PersistentVolumeClaim",
    "ResourceQuota",
    "Service",
]
WAIT = ("--wait", "--timeout", "3m")


@dataclass
class Check:
    """One check of the run: what was found and whether the chart keeps its word."""

    name: str
    passed: bool
    detail: str


@dataclass
class State:
    """The release at one moment: the pods, the checksum of the settings, the model."""

    pods: set[str]
    checksums: set[str]
    digest: str

    @property
    def size(self) -> int:
        return len(self.pods)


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
        print(f"{name:<50} {'ok' if passed else 'FAILED'}   {detail}", flush=True)

    def passed(self) -> bool:
        return not self.error and all(check.passed for check in self.checks)

    def write(self, path: Path, finished: bool) -> None:
        """Write the results of the run to ``path``."""
        report = {
            "homework": "hw14",
            "date": datetime.now(UTC).isoformat(timespec="seconds"),
            "release": RELEASE,
            "chart": str(CHART.relative_to(ROOT)),
            "helm": subprocess.run(
                ["helm", "version", "--short"], capture_output=True, text=True
            ).stdout.strip(),
            "namespace": self.namespace,
            "cluster": cluster_info(),
            "checks": [asdict(check) for check in self.checks],
            "error": self.error,
            "namespace_deleted": finished,
            "passed": self.passed() and finished,
            "duration_seconds": round(time.monotonic() - self.started),
        }
        path.write_text(json.dumps(report, indent=2) + "\n")


def helm(*args: str, timeout: int = 300, with_errors: bool = False) -> str:
    """Run ``helm`` and return what it printed; a failed call raises its error text.

    ``helm test`` reports the run of a test on its error stream; ``with_errors`` returns
    both streams.
    """
    result = subprocess.run(
        ["helm", *args], capture_output=True, text=True, timeout=timeout
    )
    if result.returncode:
        raise RuntimeError(f"helm {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result.stdout + result.stderr if with_errors else result.stdout


def docker(*args: str) -> str:
    """Run ``docker`` and return its output; a failed call raises its error text."""
    result = subprocess.run(
        ["docker", *args], capture_output=True, text=True, timeout=120
    )
    if result.returncode:
        raise RuntimeError(f"docker {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result.stdout


def in_image(image: str) -> str:
    """The SHA-256 of the model file inside an image."""
    return docker("run", "--rm", image, "sha256sum", "/model/model.onnx").split()[0]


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


def short(checksums: set[str]) -> str:
    """The beginning of the one checksum of a release."""
    return next(iter(checksums))[:8]


def rendered(namespace: str, *args: str) -> list[dict[str, Any]]:
    """The objects that ``helm template`` renders for the release."""
    text = helm("template", RELEASE, str(CHART), "-n", namespace, *args)
    return [document for document in yaml.safe_load_all(text) if document]


def cluster_info() -> dict[str, str]:
    """The context and the version of the cluster that ran the check."""
    version = json.loads(cluster.run("version", "-o", "json"))["serverVersion"]
    return {
        "context": cluster.run("config", "current-context").strip(),
        "version": version["gitVersion"],
    }


def require() -> None:
    """Refuse to start without helm, without an image, or without the cluster."""
    if not shutil.which("helm"):
        raise SystemExit("helm is not installed: brew install helm")
    missing = [
        image
        for image in (SERVICE_IMAGE, MODEL_IMAGE, OTHER_MODEL_IMAGE)
        if subprocess.run(
            ["docker", "image", "inspect", image], capture_output=True
        ).returncode
    ]
    if missing:
        raise SystemExit(
            f"images not found: {', '.join(missing)}. "
            "Build them as written in the READMEs of HW8, HW10 and HW11."
        )
    try:
        cluster.run("get", "nodes", "--request-timeout=10s")
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        raise SystemExit(f"the cluster does not answer: {error}") from None


def remove_release(namespace: str) -> None:
    """Uninstall the release if it is there, then delete the namespace with the rest."""
    if RELEASE in helm("list", "-n", namespace, "-q").split():
        helm("uninstall", RELEASE, "-n", namespace)
    exists = cluster.run(
        "get", "namespace", namespace, "--ignore-not-found", "-o", "name"
    )
    if exists.strip():
        cluster.run("delete", "namespace", namespace, "--timeout=180s")


class Checker:
    """The checks of one run, on the release of that run."""

    def __init__(self, namespace: str, key: str, report: Report) -> None:
        self.namespace = namespace
        self.key = key
        self.report = report
        self.installed = State(
            set(), set(), ""
        )  # set by the first check on the cluster

    def run(self) -> None:
        self.report.run("helm lint", self.lint)
        self.report.run("helm template renders the chart", self.render)
        self.report.run("revision 1: two pods serve the model", self.install)
        self.report.run("revision 2: one pod, one row per request", self.one_row)
        self.report.run("revision 3: another model image", self.other_model)
        self.report.run("rollback to revision 1", self.rollback)
        self.report.run("the history of the release", self.history)
        self.report.run("helm test", self.test)

    # Helpers

    def rollout(self) -> None:
        """Wait until the rollout is over: the new pods ready and the old ones gone.

        ``--wait`` returns as soon as the new pods answer; the old ones need the few
        seconds of their ``preStop`` pause to go away, and until then they count.
        """
        wait_until("the end of the rollout", self.settled)

    def settled(self) -> list[dict[str, Any]] | None:
        """The pods of the release, once none is terminating and all are ready."""
        pods = self.pods()
        leaving = any(pod["metadata"].get("deletionTimestamp") for pod in pods)
        if pods and not leaving and all(is_ready(pod) for pod in pods):
            return pods
        return None

    def release(self, *args: str) -> None:
        """Install or upgrade the release and wait for the end of the rollout."""
        helm(*args, str(CHART), "-n", self.namespace, *WAIT)
        self.rollout()

    def pods(self) -> list[dict[str, Any]]:
        return cluster.objects("get", "pods", "-l", PODS, namespace=self.namespace)

    def ready(self) -> int:
        """The number of pods of the release that are ready."""
        return sum(is_ready(pod) for pod in self.pods())

    def state(self) -> State:
        """The pods of the release, the checksum of their settings, the model file."""
        pods = self.pods()
        digest = cluster.run(
            "exec",
            f"deployment/{SERVICE}",
            "--",
            "sha256sum",
            MODEL_FILE,
            namespace=self.namespace,
        ).split()[0]
        return State(
            {pod["metadata"]["uid"] for pod in pods},
            {pod["metadata"]["annotations"]["checksum/config"] for pod in pods},
            digest,
        )

    def health(self) -> tuple[int, str]:
        with cluster.service_port(self.namespace, SERVICE) as port:
            return request(port, "/health")

    def post(self, rows: int, api_key: str = "") -> tuple[int, str]:
        """A prediction request with ``rows`` rows to the Service."""
        body = {"features": [[float(row)] * 8 for row in range(rows)]}
        with cluster.service_port(self.namespace, SERVICE) as port:
            return request(port, "/predict", body, api_key=api_key)

    # Checks

    def lint(self) -> str:
        return helm("lint", str(CHART)).strip().splitlines()[-1]

    def render(self) -> str:
        objects = rendered(self.namespace)
        kinds = sorted(document["kind"] for document in objects)
        if not set(KINDS) <= set(kinds):
            raise Failure(f"{len(objects)} objects: {', '.join(kinds)}")
        names = sorted(
            f"{document['kind']} {document['metadata']['name']}" for document in objects
        )
        return f"{len(objects)} objects: " + ", ".join(names)

    def install(self) -> str:
        """Install the chart with its defaults: two pods and the model of the values."""
        self.release("install", RELEASE)
        self.installed = self.state()
        status, body = self.health()
        if (
            self.installed.size != 2
            or self.ready() != 2
            or status != 200
            or self.installed.digest != in_image(MODEL_IMAGE)
        ):
            raise Failure(
                f"{self.installed.size} pods, {self.ready()} ready, /health {status}, "
                f"model {self.installed.digest[:16]}..."
            )
        accuracy = json.loads(body)["val_accuracy"]
        return (
            f"2 pods ready, val_accuracy {accuracy}; "
            f"model {self.installed.digest[:16]}... as in {MODEL_IMAGE}"
        )

    def one_row(self) -> str:
        """Upgrade with test-values.yaml: one pod, MAX_BATCH 1, and every pod is new."""
        before = self.installed
        self.release("upgrade", RELEASE, "-f", str(TEST_VALUES))
        after = self.state()
        refused, accepted = (
            self.post(2, api_key=self.key),
            self.post(1, api_key=self.key),
        )
        problems = []
        if after.size != 1 or self.ready() != 1:
            problems.append(f"{after.size} pods, {self.ready()} ready")
        if after.pods & before.pods:
            problems.append("old pods were kept")
        if after.checksums == before.checksums:
            problems.append("the checksum did not change")
        if (refused[0], accepted[0]) != (413, 200):
            problems.append(f"two rows -> {refused[0]}, one row -> {accepted[0]}")
        if after.digest != before.digest:
            problems.append("the model changed")
        if problems:
            raise Failure("; ".join(problems))
        checksums = f"{short(before.checksums)} -> {short(after.checksums)}"
        return (
            f"1 new pod, checksum {checksums}; "
            f"two rows -> 413 {refused[1]}, one row -> 200; the model is the same"
        )

    def other_model(self) -> str:
        """Upgrade with another model image: its model lands in the volume."""
        self.release(
            "upgrade",
            RELEASE,
            "--set",
            f"model.repository={OTHER_MODEL_IMAGE.split(':')[0]}",
            "--set",
            f"model.tag={OTHER_MODEL_IMAGE.split(':')[1]}",
        )
        after = self.state()
        status, body = self.health()
        if (
            status != 200
            or after.digest != in_image(OTHER_MODEL_IMAGE)
            or self.ready() != 2
        ):
            raise Failure(
                f"/health {status}, {self.ready()} ready, model {after.digest[:16]}..."
            )
        accuracy = json.loads(body)["val_accuracy"]
        return (
            f"model {after.digest[:16]}... as in {OTHER_MODEL_IMAGE}; "
            f"val_accuracy {accuracy}; {self.ready()} pods ready"
        )

    def rollback(self) -> str:
        """Roll back to revision 1: its pods, its settings and its model are back."""
        helm("rollback", RELEASE, "1", "-n", self.namespace, *WAIT)
        self.rollout()
        after = self.state()
        status, body = self.post(2, api_key=self.key)
        before = self.installed
        if (
            after.size != 2
            or self.ready() != 2
            or after.digest != before.digest
            or after.checksums != before.checksums
            or status != 200
        ):
            raise Failure(
                f"{self.ready()} pods ready, model {after.digest[:16]}..., "
                f"two rows -> {status}"
            )
        accuracy = json.loads(self.health()[1])["val_accuracy"]
        return (
            f"2 pods ready, val_accuracy {accuracy}; the model is "
            f"{after.digest[:16]}... as after the install; two rows -> {status}; "
            f"checksum {short(after.checksums)} again"
        )

    def history(self) -> str:
        revisions = json.loads(
            helm("history", RELEASE, "-n", self.namespace, "-o", "json")
        )
        numbers = [revision["revision"] for revision in revisions]

        def values(number: int) -> str:
            return helm(
                "get",
                "values",
                RELEASE,
                "-n",
                self.namespace,
                "--revision",
                str(number),
            )

        if numbers != [1, 2, 3, 4] or values(1) != values(4):
            raise Failure(f"revisions {numbers}; revision 4 differs from revision 1")
        return f"revisions {numbers}; the values of revision 4 are those of revision 1"

    def test(self) -> str:
        output = helm(
            "test", RELEASE, "-n", self.namespace, "--timeout", "2m", with_errors=True
        )
        lines = [line.strip() for line in output.splitlines() if "health:" in line]
        return lines[-1] if lines else output.strip().splitlines()[-1]


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the Helm chart of the service.")
    parser.add_argument(
        "--namespace",
        default=NAMESPACE,
        help="created for the check and deleted after it",
    )
    parser.add_argument(
        "--output", type=Path, default=Path(__file__).resolve().parents[2] / "hw14.json"
    )
    args = parser.parse_args()
    require()

    report = Report(args.namespace)
    started = time.monotonic()
    try:
        remove_release(args.namespace)  # a leftover of an interrupted check
        cluster.run("create", "namespace", args.namespace)
        key = secrets.token_urlsafe(24)
        cluster.run(
            "create",
            "secret",
            "generic",
            "serve-secret",
            "--from-file=api-key=/dev/stdin",
            namespace=args.namespace,
            stdin=key,
        )
        Checker(args.namespace, key, report).run()
    except Abort:
        report.error = "the check stopped after the failed call above"
    finally:
        try:
            remove_release(args.namespace)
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
