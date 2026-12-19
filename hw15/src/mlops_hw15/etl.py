"""ETL of the daily CSV with blob measurements: extract, transform and load."""

import os
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pandas as pd

HW_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("BLOB_DATA_DIR", HW_DIR / "data"))
LABELS = (0, 1, 2)
FEATURES = [f"x{i}" for i in range(1, 9)]
TABLE = "measurements"


def raw_path(day: str, data_dir: Path = DATA_DIR) -> Path:
    """The file of one day as the instrument writes it: ``raw/blobs_<day>.csv``."""
    return data_dir / "raw" / f"blobs_{day}.csv"


def staged_path(day: str, data_dir: Path = DATA_DIR) -> Path:
    """The copy of the raw file that the transform reads: ``staging/<day>.csv``."""
    return data_dir / "staging" / f"{day}.csv"


def processed_path(day: str, data_dir: Path = DATA_DIR) -> Path:
    """The cleaned file that the load reads: ``processed/<day>.csv``."""
    return data_dir / "processed" / f"{day}.csv"


def warehouse(data_dir: Path = DATA_DIR) -> Path:
    """The SQLite file that every day is loaded into."""
    return data_dir / "warehouse.sqlite"


def read(path: Path) -> pd.DataFrame:
    """Read a CSV as text: an empty cell stays empty, and a broken row stays in."""
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def extract(day: str, data_dir: Path = DATA_DIR) -> dict[str, Any]:
    """Copy the raw file of the day into the staging folder.

    Nothing is checked here: the file is taken as it is, and the transform decides
    which rows are usable.
    """
    frame = read(raw_path(day, data_dir))
    staged = staged_path(day, data_dir)
    staged.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(staged, index=False)
    return {"file": staged.name, "rows": len(frame)}


def usable_rows(frame: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """The rows with eight numbers and a label that is one of the classes.

    Returns the rows as numbers and how many rows were not usable.
    """
    numbers = frame[FEATURES].apply(pd.to_numeric, errors="coerce")
    labels = pd.to_numeric(frame["label"], errors="coerce").where(lambda x: x % 1 == 0)
    usable = numbers.notna().all(axis=1) & labels.notna() & labels.isin(LABELS)
    clean = pd.concat([numbers, labels.rename("label")], axis=1)[usable]
    return clean.reset_index(drop=True), int((~usable).sum())


def without_duplicates(frame: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """The frame without the rows that repeat an earlier one, and how many went."""
    unique = frame.drop_duplicates().reset_index(drop=True)
    return unique, int(len(frame) - len(unique))


def transform(day: str, data_dir: Path = DATA_DIR) -> dict[str, Any]:
    """Drop the invalid rows and the duplicates, add the radius, write the file.

    The radius is the distance of a blob from the origin: the square root of the sum
    of its squared features.
    """
    frame = read(staged_path(day, data_dir))
    clean, invalid = usable_rows(frame)
    clean, duplicates = without_duplicates(clean)
    if clean.empty:
        # A day with nothing usable fails the pipeline: it is not an empty success.
        raise ValueError(f"no usable row in {staged_path(day, data_dir).name}")
    clean["radius"] = (clean[FEATURES] ** 2).sum(axis=1) ** 0.5
    processed = processed_path(day, data_dir)
    processed.parent.mkdir(parents=True, exist_ok=True)
    clean[FEATURES + ["label", "radius"]].to_csv(processed, index=False)
    return {
        "file": processed.name,
        "rows_in": len(frame),
        "invalid": invalid,
        "duplicates": duplicates,
        "rows_out": len(clean),
    }


def load(day: str, data_dir: Path = DATA_DIR) -> dict[str, Any]:
    """Replace the rows of the day in the warehouse with the processed file.

    Loading the same day again ends with the same rows and not with twice as many.
    """
    frame = pd.read_csv(processed_path(day, data_dir))
    with warehouse_connection(data_dir) as connection:
        connection.execute(f"DELETE FROM {TABLE} WHERE day = ?", (day,))
        frame.assign(day=day).to_sql(TABLE, connection, if_exists="append", index=False)
        days = connection.execute(f"SELECT COUNT(DISTINCT day) FROM {TABLE}").fetchone()
    return {
        "date": day,
        "rows": len(frame),
        "mean_radius": round(float(frame["radius"].mean()), 3),
        "days_in_warehouse": int(days[0]),
    }


@contextmanager
def warehouse_connection(data_dir: Path = DATA_DIR) -> Generator[sqlite3.Connection]:
    """A connection to the warehouse with its table; it commits and closes at exit."""
    connection = sqlite3.connect(warehouse(data_dir))
    columns = ", ".join(f"{feature} REAL" for feature in FEATURES)
    try:
        connection.execute(
            f"CREATE TABLE IF NOT EXISTS {TABLE} "
            f"(day TEXT, {columns}, label INTEGER, radius REAL)"
        )
        yield connection
        connection.commit()
    finally:
        connection.close()


def rows_of_day(day: str, data_dir: Path = DATA_DIR) -> list[tuple[Any, ...]]:
    """The rows of one day in the warehouse, for tests and checks."""
    if not warehouse(data_dir).exists():
        return []
    with warehouse_connection(data_dir) as connection:
        return connection.execute(
            f"SELECT * FROM {TABLE} WHERE day = ? ORDER BY label, x1", (day,)
        ).fetchall()
