import importlib.util
from datetime import timedelta
from pathlib import Path

import pandas as pd
import pytest
from airflow import DAG
from airflow.operators.python import PythonOperator
from airflow.sensors.filesystem import FileSensor

from mlops_hw15 import etl

DAY = "20261218"
RAW = """\
x1,x2,x3,x4,x5,x6,x7,x8,label
-2.14,3.38,-1.22,0.79,-0.51,2.19,1.63,-3.08,0
-2.14,3.38,-1.22,0.79,-0.51,2.19,1.63,-3.08,0
4.26,-1.73,2.91,-0.44,3.62,0.85,-2.27,1.05,1
4.02,,2.75,-0.31,3.41,0.92,-2.10,1.21,1
-5.31,2.86,0.44,-3.72,1.29,-0.83,4.05,2.58,2
-5.42,2.61,0.71,-3.48,1.55,-1.02,3.79,2.30,2
-5.02,3.11,0.62,-3.95,1.02,-0.61,3.86,2.91,7
"""
FIRST_RADIUS = (
    5.943  # the first row by hand: the root of the sum of its squared features
)
DAG_FILE = Path(__file__).resolve().parents[1] / "dags" / "blob_etl.py"


@pytest.fixture
def day(tmp_path: Path) -> str:
    """A data folder with the raw file of one day in it."""
    path = etl.raw_path(DAY, tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(RAW)
    return DAY


@pytest.fixture(scope="module")
def dag() -> DAG:
    """The DAG, imported straight from its file: no database of Airflow is needed."""
    spec = importlib.util.spec_from_file_location("blob_etl", DAG_FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    found = module.dag
    assert isinstance(found, DAG)
    return found


def processed(data_dir: Path, day: str = DAY) -> pd.DataFrame:
    return pd.read_csv(etl.processed_path(day, data_dir))


def test_extract_copies_the_raw_file_as_it_is(tmp_path: Path, day: str) -> None:
    found = etl.extract(day, tmp_path)

    assert found == {"file": "20261218.csv", "rows": 7}
    assert etl.staged_path(day, tmp_path).read_text() == RAW


def test_extract_fails_when_the_file_is_not_there(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        etl.extract("20260101", tmp_path)


def test_transform_drops_the_invalid_rows_and_the_duplicates(
    tmp_path: Path, day: str
) -> None:
    etl.extract(day, tmp_path)

    report = etl.transform(day, tmp_path)

    assert (report["rows_in"], report["invalid"], report["duplicates"]) == (7, 2, 1)
    assert (report["rows_out"], report["file"]) == (4, "20261218.csv")
    assert sorted(processed(tmp_path)["label"]) == [0, 1, 2, 2]


def test_transform_fails_when_no_row_is_usable(tmp_path: Path) -> None:
    """A day with nothing usable is a failure of the pipeline, not an empty success."""
    etl.raw_path(DAY, tmp_path).parent.mkdir(parents=True)
    header = "x1,x2,x3,x4,x5,x6,x7,x8,label"
    etl.raw_path(DAY, tmp_path).write_text(f"{header}\n1,2,3,4,5,6,7,8,9\n")
    etl.extract(DAY, tmp_path)

    with pytest.raises(ValueError, match="no usable row"):
        etl.transform(DAY, tmp_path)


def test_transform_adds_the_radius_of_every_blob(tmp_path: Path, day: str) -> None:
    etl.extract(day, tmp_path)
    etl.transform(day, tmp_path)

    frame = processed(tmp_path)

    assert list(frame) == [*etl.FEATURES, "label", "radius"]
    assert frame["radius"].iloc[0] == pytest.approx(FIRST_RADIUS, abs=0.001)
    expected = (frame[etl.FEATURES] ** 2).sum(axis=1) ** 0.5
    assert frame["radius"].tolist() == pytest.approx(expected.tolist())


def test_load_puts_the_day_into_the_warehouse(tmp_path: Path, day: str) -> None:
    etl.extract(day, tmp_path)
    etl.transform(day, tmp_path)

    summary = etl.load(day, tmp_path)

    assert summary["rows"] == 4
    assert summary["days_in_warehouse"] == 1
    assert summary["mean_radius"] == pytest.approx(
        processed(tmp_path)["radius"].mean(), abs=0.001
    )
    rows = etl.rows_of_day(day, tmp_path)
    assert len(rows) == 4
    assert all(row[0] == day for row in rows)


def test_loading_the_same_day_again_changes_nothing(tmp_path: Path, day: str) -> None:
    etl.extract(day, tmp_path)
    etl.transform(day, tmp_path)
    etl.load(day, tmp_path)

    again = etl.load(day, tmp_path)

    assert again["rows"] == 4
    assert len(etl.rows_of_day(day, tmp_path)) == 4


def test_another_day_adds_its_rows_and_leaves_the_first(
    tmp_path: Path, day: str
) -> None:
    for step in (etl.extract, etl.transform, etl.load):
        step(day, tmp_path)
    other = "20261219"
    etl.raw_path(other, tmp_path).write_text(RAW)
    for step in (etl.extract, etl.transform, etl.load):
        step(other, tmp_path)

    assert len(etl.rows_of_day(day, tmp_path)) == 4
    assert len(etl.rows_of_day(other, tmp_path)) == 4


def test_without_duplicates_counts_what_went() -> None:
    frame = pd.DataFrame({"a": [1.0, 1.0, 2.0], "label": [0, 0, 1]})

    unique, duplicates = etl.without_duplicates(frame)

    assert unique["a"].tolist() == [1.0, 2.0]
    assert duplicates == 1


def test_the_dag_waits_for_the_day_and_retries_once(dag: DAG) -> None:
    tasks = dag.tasks

    assert [task.task_id for task in tasks] == [
        "wait_for_file",
        "extract",
        "transform",
        "load",
    ]
    assert dag.schedule_interval == "@daily"
    assert all(task.retries == 1 for task in tasks)
    assert dag.get_task("load").retry_delay == timedelta(minutes=1)
    sensor = dag.get_task("wait_for_file")
    assert isinstance(sensor, FileSensor)
    assert sensor.filepath == etl.raw_path("{{ ds_nodash }}").as_posix()
    assert sensor.mode == "reschedule" and sensor.timeout == 60 * 60


def test_the_tasks_pass_the_day_to_the_functions(dag: DAG) -> None:
    operators = [task for task in dag.tasks if isinstance(task, PythonOperator)]

    assert [task.task_id for task in operators] == ["extract", "transform", "load"]
    assert [task.python_callable for task in operators] == [
        etl.extract,
        etl.transform,
        etl.load,
    ]
    assert all(task.op_kwargs == {"day": "{{ ds_nodash }}"} for task in operators)
    assert dag.get_task("wait_for_file").downstream_task_ids == {"extract"}
    assert dag.get_task("load").upstream_task_ids == {"transform"}
