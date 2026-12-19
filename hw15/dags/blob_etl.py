"""ETL of the daily CSV of blob measurements: wait, extract, transform, load."""

from datetime import timedelta

import pendulum
from airflow import DAG
from airflow.operators.python import PythonOperator
from airflow.sensors.filesystem import FileSensor

from mlops_hw15 import etl

DESCRIPTION = "Clean the daily CSV of blob measurements and load it into a warehouse"

with DAG(
    dag_id="blob_etl",
    description=DESCRIPTION,
    schedule="@daily",
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    catchup=False,
    max_active_runs=1,
    default_args={"owner": "mlops", "retries": 1, "retry_delay": timedelta(minutes=1)},
    tags=["etl"],
) as dag:
    wait_for_file = FileSensor(
        task_id="wait_for_file",
        # The file of the day of the run: raw/blobs_20261218.csv on 2026-12-18.
        filepath=etl.raw_path("{{ ds_nodash }}").as_posix(),
        # Between two looks the task gives its slot back, so other tasks can run.
        mode="reschedule",
        poke_interval=60,
        timeout=60 * 60,  # give up after an hour, then the retry waits for it again
    )
    extract = PythonOperator(
        task_id="extract",
        python_callable=etl.extract,
        op_kwargs={"day": "{{ ds_nodash }}"},
    )
    transform = PythonOperator(
        task_id="transform",
        python_callable=etl.transform,
        op_kwargs={"day": "{{ ds_nodash }}"},
    )
    load = PythonOperator(
        task_id="load", python_callable=etl.load, op_kwargs={"day": "{{ ds_nodash }}"}
    )

    wait_for_file >> extract >> transform >> load
