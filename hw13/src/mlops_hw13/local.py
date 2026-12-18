"""Run the shell steps of the workflow on this machine and save what happened.

The steps with an action (checkout, setup-uv, upload-artifact) need GitHub and are
skipped here. Every other step runs with ``bash`` in the folder the workflow names,
with the values of the matrix filled in. Docker has to run for the Docker job.
"""

import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from mlops_hw13.summary import percent, read_coverage, read_tests

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github/workflows/ci.yml"
IMAGE = "blob-serve:ci"
EXPRESSION = re.compile(r"\$\{\{ *([\w.-]+) *\}\}")
STEP_TIMEOUT = 900
TAIL_LINES = 12


@dataclass
class Step:
    """One step of the workflow as it ran here."""

    name: str
    status: str  # ok, failed or skipped
    seconds: float = 0.0
    output: str = ""


def expand(text: str, values: dict[str, str]) -> str:
    """Fill the ``${{ }}`` expressions of a step with the values of the matrix."""

    def fill(match: re.Match[str]) -> str:
        name = match.group(1).removeprefix("matrix.")
        if name not in values:
            raise KeyError(f"{name} is only known inside GitHub")
        return values[name]

    return EXPRESSION.sub(fill, text)


def combinations(job: dict[str, Any]) -> list[dict[str, str]]:
    """Every set of matrix values of a job; one empty set for a job without a matrix."""
    matrix = job.get("strategy", {}).get("matrix", {})
    lists = {key: value for key, value in matrix.items() if isinstance(value, list)}
    names = list(lists)
    sets = itertools.product(*lists.values())
    return [dict(zip(names, values, strict=True)) for values in sets] or [{}]


def run_steps(
    job: dict[str, Any], values: dict[str, str], summary: Path, log: str
) -> list[Step]:
    """Run the shell steps of a job for one set of matrix values, as the runner would.

    A failed step fails the job: the steps after it are skipped, except those with
    ``if: always()``. The text a step appends to ``$GITHUB_STEP_SUMMARY`` goes to
    the file ``summary``.
    """
    folder = job.get("defaults", {}).get("run", {}).get("working-directory", ".")
    steps = []
    failed = False
    for step in job["steps"]:
        if "run" not in step:
            continue  # an action: it needs GitHub
        label = step.get("name") or step["run"].strip().splitlines()[0]
        always = str(step.get("if", "")).strip() == "always()"
        if failed and not always:
            steps.append(Step(label, "skipped"))
            continue
        started = time.monotonic()
        result = subprocess.run(
            ["bash", "-e", "-o", "pipefail", "-c", expand(step["run"], values)],
            cwd=ROOT / expand(folder, values),
            # A GitHub runner has no active virtual environment: neither do these steps.
            env={
                **{k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"},
                "GITHUB_STEP_SUMMARY": str(summary),
            },
            capture_output=True,
            text=True,
            timeout=STEP_TIMEOUT,
        )
        seconds = round(time.monotonic() - started, 1)
        output = f"{result.stdout}{result.stderr}".strip()
        status = "ok" if result.returncode == 0 else "failed"
        failed = failed or status == "failed"
        tail = (
            "\n".join(output.splitlines()[-TAIL_LINES:]) if status == "failed" else ""
        )
        steps.append(Step(label, status, seconds, tail))
        print(f"{log:<12} {status:<7} {seconds:>6} s  {label}", flush=True)
    return steps


def actions(workflow: dict[str, Any]) -> list[str]:
    """The actions the workflow uses, without their version."""
    uses = {
        step["uses"].split("@")[0]
        for job in workflow["jobs"].values()
        for step in job["steps"]
        if "uses" in step
    }
    return sorted(uses)


def test_results(project: str) -> dict[str, Any]:
    """The counts and the coverage of the reports that pytest wrote for a project."""
    reports = ROOT / project / "reports"
    tests = read_tests(reports / "junit.xml")
    files = read_coverage(reports / "coverage.xml")
    statements = sum(file.statements for file in files)
    covered = sum(file.covered for file in files)
    return {
        "tests": tests.total,
        "passed": tests.passed,
        "failed": tests.failures,
        "skipped": tests.skipped,
        "coverage": percent(covered, statements),
        "covered": covered,
        "statements": statements,
        "files": {file.name: percent(file.covered, file.statements) for file in files},
    }


def image_size() -> int:
    """The size of the built image in megabytes."""
    size = subprocess.run(
        ["docker", "image", "inspect", IMAGE, "--format", "{{.Size}}"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return round(int(size) / 1e6)


def main() -> int:
    workflow = yaml.safe_load(WORKFLOW.read_text())
    started = time.monotonic()
    runs = []
    for name, job in workflow["jobs"].items():
        for values in combinations(job):
            log = values.get("project") or name
            with tempfile.TemporaryDirectory() as tmp:
                summary = Path(tmp) / "summary.md"
                steps = run_steps(job, values, summary, log)
                passed = all(step.status != "failed" for step in steps)
                text = summary.read_text() if summary.exists() else ""
            runs.append(
                {
                    "job": expand(job.get("name", name), values),
                    "passed": passed,
                    "steps": [asdict(step) for step in steps],
                    "summary": text,
                }
            )

    passed = all(run["passed"] for run in runs)
    projects = [values["project"] for values in combinations(workflow["jobs"]["test"])]
    report = {
        "homework": "hw13",
        "date": datetime.now(UTC).isoformat(timespec="seconds"),
        "workflow": str(WORKFLOW.relative_to(ROOT)),
        "jobs": runs,
        "tests": {project: test_results(project) for project in projects}
        if passed
        else {},
        "image": {"name": IMAGE, "size_mb": image_size()} if passed else {},
        "not_run_here": actions(workflow),
        "passed": passed,
        "duration_seconds": round(time.monotonic() - started),
    }
    output = Path(__file__).resolve().parents[2] / "hw13.json"
    output.write_text(json.dumps(report, indent=2) + "\n")
    for run in runs:
        if run["summary"]:
            print(f"\n{run['summary']}")
    print(f"{'passed' if passed else 'FAILED'}, {report['duration_seconds']} s")
    print(f"results: {output}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
