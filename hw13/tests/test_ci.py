import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from mlops_hw13 import local
from mlops_hw13.summary import (
    Covered,
    percent,
    read_coverage,
    read_tests,
    summary,
)

JUNIT = """\
<testsuites name="pytest tests">
  <testsuite name="pytest" errors="1" failures="1" skipped="1" tests="5" time="1.5">
    <testcase classname="tests.test_a" name="test_ok" time="0.1"/>
    <testcase classname="tests.test_a" name="test_skipped" time="0.0">
      <skipped type="pytest.skip" message="kubectl is not installed"/>
    </testcase>
    <testcase classname="tests.test_b" name="test_wrong" time="0.1">
      <failure message="assert 401 == 200&#10;where 401 = response.status_code"
      >traceback</failure>
    </testcase>
    <testcase classname="tests.test_b" name="test_broken" time="0.0">
      <error message="fixture 'client' not found">traceback</error>
    </testcase>
  </testsuite>
</testsuites>
"""
COVERAGE = """\
<coverage line-rate="0.5" branch-rate="0.5" lines-covered="3" lines-valid="6">
  <packages>
    <package name="mlops_hw8" line-rate="1" branch-rate="1">
      <classes>
        <class name="mlops_hw8.app" filename="mlops_hw8/app.py" line-rate="1">
          <lines><line number="1" hits="1"/><line number="2" hits="3"/></lines>
        </class>
      </classes>
    </package>
    <package name="mlops_hw8" line-rate="0.25">
      <classes>
        <class name="mlops_hw8.export" filename="mlops_hw8/export.py" line-rate="0.25">
          <lines><line number="1" hits="1"/><line number="2" hits="0"/>
          <line number="3" hits="0"/><line number="4" hits="0"/></lines>
        </class>
      </classes>
    </package>
  </packages>
</coverage>
"""


def write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text)
    assert ET.parse(path).getroot().tag  # well-formed XML
    return path


def test_read_tests_counts_and_names_what_did_not_pass(tmp_path: Path) -> None:
    tests = read_tests(write(tmp_path, "junit.xml", JUNIT))

    assert (tests.total, tests.passed, tests.skipped) == (5, 2, 1)
    assert (tests.failures, tests.errors, tests.seconds) == (1, 1, 1.5)
    assert tests.failed == [
        "tests.test_b::test_wrong: assert 401 == 200",
        "tests.test_b::test_broken: fixture 'client' not found",
    ]


def test_read_coverage_counts_the_statements_of_every_file(tmp_path: Path) -> None:
    files = read_coverage(write(tmp_path, "coverage.xml", COVERAGE))

    assert files == [
        Covered("mlops_hw8/app.py", 2, 2),
        Covered("mlops_hw8/export.py", 4, 1),
    ]
    assert percent(1, 4) == "25%"
    assert percent(0, 0) == "-"


def test_summary_holds_the_tests_and_the_table(tmp_path: Path) -> None:
    write(tmp_path, "junit.xml", JUNIT)
    write(tmp_path, "coverage.xml", COVERAGE)

    text = summary("hw8", tmp_path)

    assert text.startswith(
        "## hw8: 2 passed, 1 failed, 1 errors, 1 skipped (1.5 s)\n\n"
    )
    assert "- `tests.test_b::test_wrong: assert 401 == 200`" in text
    assert "| `mlops_hw8/export.py` | 4 | 1 | 25% |" in text
    assert "| **Total** | **6** | **3** | **50%** |" in text


def test_summary_without_reports_says_so(tmp_path: Path) -> None:
    assert summary("hw4", tmp_path) == "## hw4: no test report, pytest did not finish\n"


def test_expand_fills_the_matrix_and_refuses_the_rest() -> None:
    values = {"project": "hw8"}

    assert local.expand("cd ${{ matrix.project }}", values) == "cd hw8"
    assert local.expand("python ../hw13/x.py ${{ matrix.project }}", values) == (
        "python ../hw13/x.py hw8"
    )
    with pytest.raises(KeyError, match="github.ref"):
        local.expand("${{ github.ref }}", values)


def test_combinations_follow_the_matrix() -> None:
    job = {"strategy": {"matrix": {"project": ["hw4", "hw8"], "python": ["3.13"]}}}

    assert local.combinations(job) == [
        {"project": "hw4", "python": "3.13"},
        {"project": "hw8", "python": "3.13"},
    ]
    assert local.combinations({"steps": []}) == [{}]


def test_run_steps_skip_after_a_failure_except_always(tmp_path: Path) -> None:
    """A failed step fails the job; only a step with ``if: always()`` still runs."""
    job = {
        "defaults": {"run": {"working-directory": str(tmp_path)}},
        "steps": [
            {"name": "first", "run": "echo hello"},
            {"name": "broken", "run": "echo oops >&2; false"},
            {"name": "after", "run": "echo never"},
            {
                "name": "cleanup",
                "run": "echo '## done' >> \"$GITHUB_STEP_SUMMARY\"",
                "if": "always()",
            },
        ],
    }
    steps = local.run_steps(job, {}, tmp_path / "summary.md", "test")

    assert [step.status for step in steps] == ["ok", "failed", "skipped", "ok"]
    assert steps[1].output == "oops"
    assert steps[3].name == "cleanup"
    assert (tmp_path / "summary.md").read_text() == "## done\n"


def test_the_workflow_is_where_the_script_looks() -> None:
    assert (local.ROOT / ".github/workflows/ci.yml").is_file()
    assert local.WORKFLOW == local.ROOT / ".github/workflows/ci.yml"
