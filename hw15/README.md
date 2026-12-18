# HW15: An ETL DAG in Apache Airflow

A daily pipeline for the CSV with blob measurements, as a DAG in Airflow 2.11. A sensor waits
for the file of the day, then `extract`, `transform` and `load` run one after the other. The
invalid rows and the duplicates are dropped, every blob gets its radius, and the day lands in a
small SQLite warehouse. The tasks hand file names and counts to each other through XCom.

## The DAG

`dags/blob_etl.py`, with the functions in `src/mlops_hw15/etl.py`:

| Task | What it does | What it pushes to XCom |
| ---- | ------------ | ---------------------- |
| `wait_for_file` | `FileSensor`: waits for `data/raw/blobs_<day>.csv`, where `<day>` is `{{ ds_nodash }}` of the run | |
| `extract` | copies the raw file into `staging/<day>.csv` as it is | `{"file": "20261218.csv", "rows": 7}` |
| `transform` | drops the rows without eight numbers and the rows whose label is no class, drops the duplicates, adds the radius, writes `processed/<day>.csv` | `{"rows_in": 7, "invalid": 2, "duplicates": 1, "rows_out": 4}` |
| `load` | replaces the rows of the day in `warehouse.sqlite` | `{"date": "20261218", "rows": 4, "mean_radius": 7.548}` |

The radius of a blob is its distance from the origin, `sqrt(x1² + x2² + … + x8²)`. A day with
no usable row fails the transform: it is not an empty success.

XCom carries what is small, names and counts; the data itself travels through the files. The
warehouse gets the columns `day`, `x1` to `x8`, `label` and `radius`, and loading the same day
again replaces its rows instead of adding a second copy.

| Setting of the DAG | Value | Why |
| ------------------ | ----- | --- |
| `schedule` | `@daily` | one run a day, at midnight UTC |
| `start_date`, `catchup` | 2026-01-01, `False` | no runs for the days before the DAG was switched on |
| `max_active_runs` | 1 | two days never load at the same time |
| `retries`, `retry_delay` | 1, one minute | a task that fails runs once more |
| `FileSensor` | `mode="reschedule"`, `poke_interval=60`, `timeout` one hour | between two looks the task gives its slot back; after an hour without the file it fails |

The example `examples/blobs.csv` has seven rows: four good ones, one repeated measurement, one
row with a missing feature and one with the label 7, which is no class.

| Folder under `hw15/` | Written by | Read by |
| -------------------- | ---------- | ------- |
| `data/raw/blobs_<day>.csv` | the instrument | the sensor and `extract` |
| `data/staging/<day>.csv` | `extract` | `transform` |
| `data/processed/<day>.csv` | `transform` | `load` |
| `data/warehouse.sqlite` | `load` | the reports |

`BLOB_DATA_DIR` moves the folder; the default is `hw15/data`.

## Usage

Airflow 2.11 runs on Python up to 3.12, so the project asks for 3.12.

```bash
cd hw15
uv sync --group dev
uv run python -m mlops_hw15.check
```

The script gives Airflow a home inside the project, `.airflow`, with its own SQLite database,
puts the example into `data/raw` as the file of the day, runs the DAG for that day with
`dag.test()`, and runs it a second time. The run of 2026-12-18, on Airflow 2.11.0:

```
$ uv run python -m mlops_hw15.check
the four tasks succeed                       ok   wait_for_file success, extract success, transform success, load success
seven rows come in, four stay                ok   transform pushed {'file': '20261218.csv', 'rows_in': 7, 'invalid': 2, 'duplicates': 1, 'rows_out': 4}
the invalid rows and the duplicates are gone ok   4 rows in the processed file: labels [0, 1, 2, 2], no missing value, no duplicate
every blob gets its radius                   ok   the first row: 5.943, by hand 5.943
the warehouse holds the day                  ok   4 rows in the warehouse, mean radius 7.548; load pushed {'date': '20261218', 'rows': 4, 'mean_radius': 7.548, 'days_in_warehouse': 1}
the second run of the day changes nothing    ok   the four tasks succeeded again, still 4 rows
6 of 6 checks passed
results: /Users/davidkurbanov/Desktop/PROJECTS/mlops/hw15/hw15.json
```

So of seven rows four stay, with a mean radius of 7.548. Before these lines Airflow 2.11
prints two warnings about its own metrics and, once per run, the line
`FileSensor.execute cannot be called outside TaskInstance!`: the sensor runs through
`dag.test()` and not through an executor. Neither comes from the DAG.

`dag.test()` runs the tasks one after the other in the same process. The scheduler is not
involved; it runs below, in Docker.

`hw15.json` holds the run: the states of the tasks, what every task pushed to XCom, and the six
checks.

```json
{
  "homework": "hw15",
  "airflow": "2.11.0",
  "dag": "blob_etl",
  "execution_date": "2026-12-18 00:00:00+00:00",
  "tasks": {"wait_for_file": "success", "extract": "success", "transform": "success", "load": "success"},
  "xcom": {"transform": {"rows_in": 7, "invalid": 2, "duplicates": 1, "rows_out": 4}},
  "passed": true
}
```

### Two things Airflow wants besides the DAG

**A connection for the sensor.** `FileSensor` looks for its path through a connection of the
type File, `fs_default`, and a fresh Airflow has none: the sensor failed with
`The conn_id 'fs_default' isn't defined`. The script sets it as an environment variable, and so
does the Compose file:

```bash
AIRFLOW_CONN_FS_DEFAULT='{"conn_type": "fs"}'
```

**The users of the web interface.** Before it runs, `dag.test()` clears the task instances of
an earlier run with the same date. For that delete SQLAlchemy sorts the tables of the models,
and the note of a DAG run refers to the users of the web interface. A script that imports the
DAG by itself has to import their model too, or its second run of a day fails with
`NoReferencedTableError: ... could not find table 'ab_user'`. The first run passes, because
there is nothing to clear yet.

## The scheduler in Docker

`Dockerfile` puts the DAG, the package and the dependencies of the lock file on the official
image `apache/airflow:2.11.0-python3.12`. `compose.yaml` runs it with the standalone command,
which starts the webserver, the scheduler and the triggerer in one container and creates the
admin user on the first start.

```bash
docker compose up -d --build
docker compose ps
docker compose logs airflow | grep 'Login with'
```

```
NAME             IMAGE                 COMMAND                  SERVICE   CREATED          STATUS                    PORTS
hw15-airflow-1   blob-airflow:2.11.0   "/usr/bin/dumb-init …"   airflow   16 seconds ago   Up 15 seconds (healthy)   0.0.0.0:8085->8080/tcp, [::]:8085->8080/tcp

$ docker compose logs airflow | grep 'Login with'
airflow-1  | standalone | Login with username: admin  password: <a new password at every start>
```

The line appears once the webserver is up, a few seconds after the container. The interface is
at [http://localhost:8085](http://localhost:8085), with `admin` and that password: logging in
with them was checked through the login form and the API of the running container.

```bash
curl -s localhost:8085/health
```

```
{"dag_processor": {"latest_dag_processor_heartbeat": null, "status": null}, "metadatabase": {"status": "healthy"}, "scheduler": {"latest_scheduler_heartbeat": "2026-12-18T10:54:04.469800+00:00", "status": "healthy"}, "triggerer": {"latest_triggerer_heartbeat": "2026-12-18T10:54:00.749316+00:00", "status": "healthy"}}
```

### A run through the scheduler

A DAG that Airflow has not seen before starts paused, and the scheduler does nothing for a
paused DAG: a triggered run stays in `queued` until the DAG is switched on. In the interface
that is the switch next to the name of the DAG; here it is a command. Once the DAG is on, the
scheduler also starts the run of the last complete day by itself, the interval from
2026-12-17 00:00 to 2026-12-18 00:00, whose `{{ ds_nodash }}` is `20261217`. So two files are
put in place: the example as the file of yesterday for that run, and as the file of today for
the run that is triggered by hand.

```bash
docker compose exec airflow bash -c 'mkdir -p data/raw; for day in $(date -u +%Y%m%d) $(date -u -d yesterday +%Y%m%d); do cp examples/blobs.csv data/raw/blobs_$day.csv; done'
docker compose exec airflow airflow dags unpause blob_etl
docker compose exec airflow airflow dags trigger blob_etl
sleep 20
docker compose exec airflow airflow dags list-runs -d blob_etl
docker compose exec airflow airflow tasks states-for-dag-run blob_etl manual__2026-12-18T10:45:43+00:00
```

```
$ docker compose exec airflow airflow dags list-runs -d blob_etl
dag_id   | run_id                               | state   | execution_date            | start_date                       | end_date
=========+======================================+=========+===========================+==================================+==================================
blob_etl | manual__2026-12-18T10:45:43+00:00    | success | 2026-12-18T10:45:43+00:00 | 2026-12-18T10:45:49.430115+00:00 | 2026-12-18T10:45:55.110461+00:00
blob_etl | scheduled__2026-12-17T00:00:00+00:00 | success | 2026-12-17T00:00:00+00:00 | 2026-12-18T10:45:42.353058+00:00 | 2026-12-18T10:45:48.397939+00:00

$ docker compose exec airflow airflow tasks states-for-dag-run blob_etl manual__2026-12-18T10:45:43+00:00
dag_id   | execution_date            | task_id       | state   | start_date                       | end_date
=========+===========================+===============+=========+==================================+==================================
blob_etl | 2026-12-18T10:45:43+00:00 | wait_for_file | success | 2026-12-18T10:45:50.588678+00:00 | 2026-12-18T10:45:50.637608+00:00
blob_etl | 2026-12-18T10:45:43+00:00 | extract       | success | 2026-12-18T10:45:51.999480+00:00 | 2026-12-18T10:45:52.051207+00:00
blob_etl | 2026-12-18T10:45:43+00:00 | transform     | success | 2026-12-18T10:45:53.400506+00:00 | 2026-12-18T10:45:53.457514+00:00
blob_etl | 2026-12-18T10:45:43+00:00 | load          | success | 2026-12-18T10:45:54.825759+00:00 | 2026-12-18T10:45:54.880597+00:00
```

Both runs went through the scheduler: the scheduled one, started by the scheduler at
10:45:42, and the manual one, triggered at 10:45:43. The button `Trigger DAG` in the interface
does what the trigger command does.

```bash
docker compose exec airflow python -c "from mlops_hw15 import etl; print(len(etl.rows_of_day('20261218')), 'rows of the day in the warehouse')"
```

```
4 rows of the day in the warehouse
```

### The retry

The instrument can create the file of the day before it has written it. An empty file is there,
so the sensor passes, and `extract` fails: pandas has no column to read. The task goes
`up_for_retry`. The file is written before the retry, a minute later:

```bash
docker compose exec airflow bash -c ': > data/raw/blobs_$(date -u +%Y%m%d).csv'
docker compose exec airflow airflow dags trigger blob_etl
docker compose exec airflow airflow tasks states-for-dag-run blob_etl manual__2026-12-18T10:52:08+00:00
docker compose exec airflow bash -c 'cp examples/blobs.csv data/raw/blobs_20261218.csv'
sleep 60
docker compose exec airflow airflow tasks states-for-dag-run blob_etl manual__2026-12-18T10:52:08+00:00
docker compose exec airflow bash -c 'ls logs/dag_id=blob_etl/run_id=manual__2026-12-18T10:52:08+00:00/task_id=extract'
```

```
$ docker compose exec airflow airflow tasks states-for-dag-run blob_etl manual__2026-12-18T10:52:08+00:00     # 4 s after the trigger
blob_etl | 2026-12-18T10:52:08+00:00 | wait_for_file | success   | 2026-12-18T10:52:10.618867+00:00 | 2026-12-18T10:52:10.684539+00:00
blob_etl | 2026-12-18T10:52:08+00:00 | extract       | up_for_retry | 2026-12-18T10:52:12.166717+00:00 | 2026-12-18T10:52:12.238474+00:00
blob_etl | 2026-12-18T10:52:08+00:00 | transform     | None      |                                  |
blob_etl | 2026-12-18T10:52:08+00:00 | load          | None      |                                  |

$ docker compose exec airflow airflow tasks states-for-dag-run blob_etl manual__2026-12-18T10:52:08+00:00     # a minute later
blob_etl | 2026-12-18T10:52:08+00:00 | wait_for_file | success   | 2026-12-18T10:52:10.618867+00:00 | 2026-12-18T10:52:10.684539+00:00
blob_etl | 2026-12-18T10:52:08+00:00 | extract       | success   | 2026-12-18T10:53:13.847176+00:00 | 2026-12-18T10:53:13.899091+00:00
blob_etl | 2026-12-18T10:52:08+00:00 | transform     | success   | 2026-12-18T10:53:15.241201+00:00 | 2026-12-18T10:53:15.295000+00:00
blob_etl | 2026-12-18T10:52:08+00:00 | load          | success   | 2026-12-18T10:53:16.661432+00:00 | 2026-12-18T10:53:16.722575+00:00

$ docker compose exec airflow bash -c 'ls logs/dag_id=blob_etl/run_id=manual__2026-12-18T10:52:08+00:00/task_id=extract'
attempt=1.log
attempt=2.log
```

The first attempt failed at 10:52:12 with `pandas.errors.EmptyDataError: No columns to parse
from file`; the second ran at 10:53:13, the minute of `retry_delay` later, and the run ended
with `success`.

One retry is one retry: when nothing changes, the task fails for good. That was seen with a
file whose only row had the label 12, which is no class: `transform` found no usable row,
failed at 10:50:09 and again at 10:51:10, and the run ended with `failed`. Fixing the raw file
before the retry did not help there: the retry of `transform` reads the staged copy of the
first `extract`, so a bad file that was read without an error has to be cleared from
`extract` on.

Stopping:

```bash
docker compose down        # the volume with the files and the warehouse stays
docker compose down -v     # and the volume goes too
```

## Dependencies

`constraints-3.12.txt` holds the lines of the official constraints of Airflow 2.11.0 for the
packages that the official image installs. The whole official file also pins the development
tools of the Airflow project, to versions older than those of this repository, so they are left
out. The lock was resolved under these constraints; when a dependency is added, pass the file
again, so that the versions stay those of Airflow: `uv add -c constraints-3.12.txt <package>`.

Without Airflow's constraints a free resolution picks other versions of the packages next to
Airflow, and the Docker image of the official release would not match the lock file.

## Tests

Without Airflow's database: the DAG is imported straight from its file.

```bash
uv run pytest      # 11 tests: the three steps, the warehouse, the settings of the DAG
uv run ruff check . && uv run ruff format --check .
uv run ty check
```
