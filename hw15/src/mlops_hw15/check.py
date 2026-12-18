"""Run the DAG once with ``dag.test()`` and check what it left behind.

Airflow gets a home inside the project, ``.airflow``, with its own small database.
The example file is put into ``data/raw`` as the file of the day, and what an earlier
run left of that day is removed first, so every run starts from the same state.
"""

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pendulum

from mlops_hw15 import etl

HW_DIR = Path(__file__).resolve().parents[2]
DAGS = HW_DIR / "dags"
EXAMPLE = HW_DIR / "examples/blobs.csv"
DAG_ID = "blob_etl"
TASKS = ("wait_for_file", "extract", "transform", "load")
# The first row of the example by hand: the root of the sum of its squared features.
FIRST_RADIUS = 5.943
SUCCESS = "success"


def prepare() -> None:
    """Give Airflow its home and its database before anything of it is imported."""
    home = HW_DIR / ".airflow"
    home.mkdir(exist_ok=True)
    settings = {
        "AIRFLOW_HOME": str(home),
        "AIRFLOW__CORE__DAGS_FOLDER": str(DAGS),
        "AIRFLOW__CORE__LOAD_EXAMPLES": "False",
        "AIRFLOW__LOGGING__LOGGING_LEVEL": "WARNING",
        # FileSensor looks for its path through a connection of the type "file".
        "AIRFLOW_CONN_FS_DEFAULT": '{"conn_type": "fs"}',
    }
    os.environ.update(settings)
    result = subprocess.run(
        [sys.executable, "-m", "airflow", "db", "migrate"],
        capture_output=True,
        text=True,
        timeout=300,
    )
    if result.returncode:
        raise RuntimeError(f"airflow db migrate failed:\n{result.stderr[-2000:]}")


def load_dag() -> Any:
    """The DAG as Airflow reads it from its folder."""
    # Before it runs, dag.test() clears the task instances of an earlier run with the
    # same date. For a delete SQLAlchemy sorts the tables of the models, and the note of
    # a DAG run refers to the users of the web interface: without their model the second
    # run of a day fails on that sort.
    import airflow.providers.fab.auth_manager.models  # noqa: F401
    from airflow.models import DagBag

    bag = DagBag(dag_folder=str(DAGS), include_examples=False)
    if bag.import_errors:
        raise RuntimeError(f"the DAG does not import: {bag.import_errors}")
    return bag.get_dag(DAG_ID)


def start_from(day: str) -> None:
    """The example file as the file of the day, and nothing left of an earlier run."""
    raw = etl.raw_path(day)
    raw.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(EXAMPLE, raw)
    etl.staged_path(day).unlink(missing_ok=True)
    etl.processed_path(day).unlink(missing_ok=True)
    if etl.warehouse().exists():
        with etl.warehouse_connection() as connection:
            connection.execute(f"DELETE FROM {etl.TABLE} WHERE day = ?", (day,))


def run_once(dag: Any, execution: Any) -> str:
    """Run the DAG for one day in this process; return the id of the run."""
    return str(dag.test(execution_date=execution).run_id)


def of_run(run_id: str) -> tuple[dict[str, str], dict[str, Any]]:
    """The state of every task of the run, and what the three tasks pushed to XCom."""
    from airflow.models import DagRun
    from airflow.utils.session import create_session

    with create_session() as session:
        run = (
            session.query(DagRun)
            .filter(DagRun.dag_id == DAG_ID, DagRun.run_id == run_id)
            .one()
        )
        states = {
            instance.task_id: str(instance.state)
            for instance in run.get_task_instances(session=session)
        }
        pushed = {
            task: run.get_task_instance(task, session=session).xcom_pull(task_ids=task)
            for task in TASKS[1:]
        }
    return states, pushed


def warehouse_counts(day: str) -> tuple[int, int]:
    """The rows of the day in the warehouse, and the number of days in it."""
    with etl.warehouse_connection() as connection:
        rows = connection.execute(
            f"SELECT COUNT(*) FROM {etl.TABLE} WHERE day = ?", (day,)
        ).fetchone()[0]
        days = connection.execute(
            f"SELECT COUNT(DISTINCT day) FROM {etl.TABLE}"
        ).fetchone()
    return int(rows), int(days[0])


def checks(report: dict[str, Any]) -> bool:
    """Run the DAG for one day, twice, and record what the two runs did."""

    def check(name: str, passed: bool, detail: str) -> None:
        report["checks"].append(
            {"name": name, "passed": bool(passed), "detail": detail}
        )
        print(f"{name:<44} {'ok' if passed else 'FAILED'}   {detail}", flush=True)

    dag = load_dag()
    execution = pendulum.instance(
        datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    )
    day = execution.strftime("%Y%m%d")
    report["execution_date"] = str(execution)
    start_from(day)

    states, pushed = of_run(run_once(dag, execution))
    report["tasks"], report["xcom"] = states, pushed
    expected = {task: SUCCESS for task in TASKS}
    check(
        "the four tasks succeed",
        states == expected,
        ", ".join(f"{task} {state}" for task, state in states.items()),
    )

    found = pushed.get("transform")
    wanted = {
        "file": f"{day}.csv",
        "rows_in": 7,
        "invalid": 2,
        "duplicates": 1,
        "rows_out": 4,
    }
    check("seven rows come in, four stay", found == wanted, f"transform pushed {found}")

    frame = pd.read_csv(etl.processed_path(day))
    clean = (
        frame.notna().to_numpy().all()
        and frame["label"].isin(etl.LABELS).all()
        and not frame.duplicated().any()
    )
    check(
        "the invalid rows and the duplicates are gone",
        bool(clean) and len(frame) == 4,
        f"{len(frame)} rows in the processed file: labels {sorted(frame['label'])}, "
        "no missing value, no duplicate",
    )

    radius = float(frame["radius"].iloc[0])
    check(
        "every blob gets its radius",
        abs(radius - FIRST_RADIUS) < 0.001,
        f"the first row: {radius:.3f}, by hand {FIRST_RADIUS}",
    )

    rows, days = warehouse_counts(day)
    mean = round(float(frame["radius"].mean()), 3)
    loaded = pushed.get("load")
    check(
        "the warehouse holds the day",
        rows == 4
        and loaded
        == {"date": day, "rows": 4, "mean_radius": mean, "days_in_warehouse": days},
        f"{rows} rows in the warehouse, mean radius {mean}; load pushed {loaded}",
    )

    again, _ = of_run(run_once(dag, execution))
    rows, _ = warehouse_counts(day)
    check(
        "the second run of the day changes nothing",
        again == expected and rows == 4,
        f"the four tasks succeeded again, still {rows} rows",
    )
    return all(item["passed"] for item in report["checks"])


def main() -> int:
    started = time.monotonic()
    prepare()
    from airflow import __version__ as airflow_version

    report: dict[str, Any] = {
        "homework": "hw15",
        "date": datetime.now(UTC).isoformat(timespec="seconds"),
        "airflow": airflow_version,
        "dag": DAG_ID,
        "checks": [],
    }
    try:
        report["passed"] = checks(report)
    except Exception as error:  # the run itself failed: keep what is known
        report["error"] = f"{type(error).__name__}: {error}"
        report["passed"] = False
        print(f"error: {report['error']}")
    report["duration_seconds"] = round(time.monotonic() - started)
    output = HW_DIR / "hw15.json"
    output.write_text(json.dumps(report, indent=2) + "\n")

    failed = sum(not item["passed"] for item in report["checks"])
    print(f"{len(report['checks']) - failed} of {len(report['checks'])} checks passed")
    print(f"results: {output}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
