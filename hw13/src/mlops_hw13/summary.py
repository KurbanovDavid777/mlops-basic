"""A Markdown summary of one project from the reports of pytest and coverage."""

import sys
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

TABLE = (
    "| File | Statements | Covered | Cover |\n| ---- | ---------: | ------: | ----: |"
)


@dataclass
class Tests:
    """The counts of one test run and the tests that did not pass."""

    total: int = 0
    failures: int = 0
    errors: int = 0
    skipped: int = 0
    seconds: float = 0.0
    failed: list[str] = field(default_factory=list)

    @property
    def passed(self) -> int:
        return self.total - self.failures - self.errors - self.skipped


@dataclass
class Covered:
    """One source file: how many statements it has and how many of them ran."""

    name: str
    statements: int
    covered: int


def percent(covered: int, statements: int) -> str:
    """The covered share of the statements, or a dash when there are none."""
    return f"{100 * covered / statements:.0f}%" if statements else "-"


def read_tests(junit: Path) -> Tests:
    """The test report of pytest from its junit XML."""
    suite = ET.parse(junit).getroot().find("testsuite")
    if suite is None:
        raise ValueError(f"{junit} has no testsuite")
    tests = Tests(
        total=int(suite.get("tests", 0)),
        failures=int(suite.get("failures", 0)),
        errors=int(suite.get("errors", 0)),
        skipped=int(suite.get("skipped", 0)),
        seconds=float(suite.get("time", 0)),
    )
    for case in suite.findall("testcase"):
        problem = case.find("failure")
        if problem is None:
            problem = case.find("error")
        if problem is not None:
            message = (problem.get("message") or "").splitlines()
            where = f"{case.get('classname')}::{case.get('name')}"
            tests.failed.append(f"{where}: {message[0][:160]}" if message else where)
    return tests


def read_coverage(coverage_xml: Path) -> list[Covered]:
    """The coverage report from its XML: one entry per source file."""
    files = []
    for source in ET.parse(coverage_xml).getroot().iter("class"):
        lines = source.findall("lines/line")
        hits = sum(int(line.get("hits", "0")) > 0 for line in lines)
        files.append(Covered(source.get("filename", "?"), len(lines), hits))
    return sorted(files, key=lambda file: file.name)


def table(files: Iterable[Covered]) -> list[str]:
    """The coverage per file and in total, as a Markdown table."""
    files = list(files)
    rows = [
        f"| `{file.name}` | {file.statements} | {file.covered} | "
        f"{percent(file.covered, file.statements)} |"
        for file in files
    ]
    statements = sum(file.statements for file in files)
    covered = sum(file.covered for file in files)
    share = percent(covered, statements)
    total = f"| **Total** | **{statements}** | **{covered}** | **{share}** |"
    return [TABLE, *rows, total]


def summary(project: str, reports: Path) -> str:
    """Markdown for the summary of a job: the tests, then the coverage per file."""
    parts = []
    junit, coverage_xml = reports / "junit.xml", reports / "coverage.xml"
    if junit.is_file():
        tests = read_tests(junit)
        parts.append(
            f"## {project}: {tests.passed} passed, {tests.failures} failed, "
            f"{tests.errors} errors, {tests.skipped} skipped ({tests.seconds:.1f} s)"
        )
        if tests.failed:
            parts.append("\n".join(f"- `{name}`" for name in tests.failed))
    else:
        parts.append(f"## {project}: no test report, pytest did not finish")
    if coverage_xml.is_file():
        parts.append("\n".join(table(read_coverage(coverage_xml))))
    return "\n\n".join(parts) + "\n"


def main() -> None:
    """Print the summary of the project named on the command line."""
    if len(sys.argv) != 3:
        raise SystemExit("usage: summary.py PROJECT REPORTS")
    print(summary(sys.argv[1], Path(sys.argv[2])), end="")


if __name__ == "__main__":
    main()
