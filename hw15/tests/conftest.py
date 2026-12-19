"""Airflow gets a home inside the project for the tests, and shows no example DAGs."""

import os
from pathlib import Path

AIRFLOW_HOME = Path(__file__).resolve().parents[1] / ".airflow"

os.environ.setdefault("AIRFLOW_HOME", str(AIRFLOW_HOME))
os.environ.setdefault("AIRFLOW__CORE__LOAD_EXAMPLES", "False")
os.environ.setdefault("AIRFLOW__LOGGING__LOGGING_LEVEL", "WARNING")
