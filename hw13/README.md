# HW13: CI/CD with GitHub Actions

A GitHub Actions workflow, [`.github/workflows/ci.yml`](../.github/workflows/ci.yml), runs on
every push to `main` and on every pull request. It lints every Python project of the repository
from its `uv.lock`, runs the tests with reports of pytest and coverage, and builds the service
image of [HW8](../hw8/) without PyTorch and starts it with a model.

## The workflow

| Job | What runs | Matrix |
| --- | --------- | ------ |
| `lint` | `uv lock --check`, `uv sync --locked --group dev`, `ruff check` and `ruff format --check`, `ty check` | hw3, hw4, hw5, hw6, hw7, hw8, hw12, hw13, hw14, hw15 |
| `test` | `uv sync --locked --group dev`, `pytest --junitxml=reports/junit.xml --cov=src --cov-report=xml:reports/coverage.xml`, a summary of the reports, the reports kept as an artifact | hw4, hw8, hw12, hw13, hw14, hw15 |
| `docker` | `docker compose config --quiet` for both Compose files, `docker build` of the service image as `blob-serve:ci`, the image has no PyTorch, a model is exported and the image serves it | |

The Docker job in detail:

| Step | What has to hold |
| ---- | ---------------- |
| Compose files are valid | `compose.yaml` with `compose.dev.yaml` of HW8, and `compose.yaml` of HW11 |
| Build the service image | `docker build -f docker/serve.Dockerfile -t blob-serve:ci .` |
| The image has no PyTorch | `importlib.util.find_spec("torch")` is `None` in the container |
| Export a model | `uv run --locked python -m mlops_hw8.export --out model/model.onnx` |
| The image serves the model | the container starts with the model mounted at `/model`, `/health` and a request with two rows answer |

Settings of the workflow:

| Setting | Value | Why |
| ------- | ----- | --- |
| `on` | push to `main`, every pull request | each homework is a pull request, so it is checked before the merge |
| `permissions` | `contents: read` | the workflow gets no write token |
| `concurrency` | the older run of the same pull request is cancelled | a new push makes the previous run of that pull request obsolete |
| `defaults.run.shell` | `bash` | every step stops at the first failed command, also inside a pipe |
| `timeout-minutes` | 15 and 20 | a hanging job does not run for hours |
| `strategy.fail-fast` | `false` | one project failing does not hide the result of the others |

The actions are `actions/checkout@v7`, `actions/upload-artifact@v7` and `astral-sh/setup-uv`,
the last one pinned to the commit of v10.4.2: setup-uv publishes no moving major tag any more.
The upload runs with `if: always()`, so the reports of a failed test run are kept too.

## The reports

Every test job ends with a summary on the page of the run, and keeps `junit.xml` and
`coverage.xml` as the artifact `pytest-<project>`. This is the summary of the local run:

```
## hw4: 13 passed, 0 failed, 0 errors, 0 skipped (1.6 s)

| File | Statements | Covered | Cover |
| ---- | ---------: | ------: | ----: |
| `mlops_hw4/__init__.py` | 0 | 0 | - |
| `mlops_hw4/block.py` | 11 | 11 | 100% |
| `mlops_hw4/data.py` | 11 | 11 | 100% |
| `mlops_hw4/model.py` | 13 | 13 | 100% |
| `mlops_hw4/train.py` | 28 | 28 | 100% |
| **Total** | **63** | **63** | **100%** |

## hw8: 6 passed, 0 failed, 0 errors, 0 skipped (5.5 s)

| File | Statements | Covered | Cover |
| ---- | ---------: | ------: | ----: |
| `mlops_hw8/__init__.py` | 0 | 0 | - |
| `mlops_hw8/app.py` | 50 | 48 | 96% |
| `mlops_hw8/block.py` | 11 | 11 | 100% |
| `mlops_hw8/data.py` | 17 | 5 | 29% |
| `mlops_hw8/export.py` | 53 | 29 | 55% |
| `mlops_hw8/model.py` | 13 | 12 | 92% |
| `mlops_hw8/train.py` | 31 | 8 | 26% |
| **Total** | **175** | **113** | **65%** |

## hw12: 4 passed, 0 failed, 0 errors, 0 skipped (0.8 s)

| File | Statements | Covered | Cover |
| ---- | ---------: | ------: | ----: |
| `mlops_hw12/__init__.py` | 0 | 0 | - |
| `mlops_hw12/check.py` | 234 | 80 | 34% |
| `mlops_hw12/cluster.py` | 42 | 18 | 43% |
| **Total** | **276** | **98** | **36%** |

## hw13: 8 passed, 0 failed, 0 errors, 0 skipped (0.1 s)

| File | Statements | Covered | Cover |
| ---- | ---------: | ------: | ----: |
| `mlops_hw13/__init__.py` | 0 | 0 | - |
| `mlops_hw13/local.py` | 100 | 65 | 65% |
| `mlops_hw13/summary.py` | 71 | 66 | 93% |
| **Total** | **171** | **131** | **77%** |

## hw14: 9 passed, 0 failed, 0 errors, 0 skipped (0.5 s)

| File | Statements | Covered | Cover |
| ---- | ---------: | ------: | ----: |
| `mlops_hw14/__init__.py` | 0 | 0 | - |
| `mlops_hw14/check.py` | 263 | 86 | 33% |
| `mlops_hw14/cluster.py` | 42 | 14 | 33% |
| **Total** | **305** | **100** | **33%** |

## hw15: 11 passed, 0 failed, 0 errors, 0 skipped (1.7 s)

| File | Statements | Covered | Cover |
| ---- | ---------: | ------: | ----: |
| `mlops_hw15/__init__.py` | 0 | 0 | - |
| `mlops_hw15/check.py` | 107 | 0 | 0% |
| `mlops_hw15/etl.py` | 69 | 68 | 99% |
| **Total** | **176** | **68** | **39%** |
```

The service module `app.py` is covered to 96% by the tests of HW8; the training and export
modules run only in the tests that train a model. The scripts that check a cluster, HW12 and
HW14, and the DAG of HW15 are run against the cluster and Airflow by their own checks, which
is why their coverage here is low.

## What changed in the other folders

| Folder | Change |
| ------ | ------ |
| hw4, hw8, hw12, hw13 | `pytest-cov` in the `dev` group; `reports/` and `.coverage` are ignored |

Nothing else: the lock files of these four projects gained `pytest-cov` and `coverage`. HW14
and HW15 came later, with `pytest-cov` from the start and in both matrices.

## Local run

The script runs the workflow on this machine, so the result does not depend on a push:

```bash
cd hw13
uv sync --group dev
uv run python -m mlops_hw13.local
```

It reads the workflow and runs every step with `run` through `bash` in the folder the workflow
names, with the values of the matrix filled in. A failed step fails its job and the steps after
it are skipped, except those with `if: always()`. The steps with an action need GitHub and are
left out. The text of the summary step goes into `hw13.json` instead of the run page. Docker
has to run.

The run of 2026-12-18: 65 steps in 21 s, of which the Docker job:

```
docker       ok         0.2 s  Compose files are valid
docker       ok         1.1 s  Build the service image
docker       ok         0.2 s  The image has no PyTorch
docker       ok         1.9 s  Export a model
docker       ok         0.2 s  Start the image with the model
docker       ok         1.1 s  The image serves the model
docker       ok         0.1 s  Stop the container
passed, 21 s
results: /Users/davidkurbanov/Desktop/PROJECTS/mlops/hw13/hw13.json
```

The first run of the script caught what GitHub would have caught: the tests of hw12 ran with
`--cov` before `pytest-cov` was in the project.

`hw13.json` holds the same run: every job with its steps and seconds, the summaries, the counts
and the coverage of every tested project, the image with its size, and the actions that only
GitHub can run.

```json
{
  "homework": "hw13",
  "workflow": ".github/workflows/ci.yml",
  "jobs": [{"job": "Lint hw3", "passed": true, "steps": [{"name": "ruff", "status": "ok", "seconds": 0.1}]}],
  "tests": {"hw8": {"tests": 6, "passed": 6, "coverage": "65%", "files": {"mlops_hw8/app.py": "96%"}}},
  "image": {"name": "blob-serve:ci", "size_mb": 467},
  "not_run_here": ["actions/checkout", "actions/upload-artifact", "astral-sh/setup-uv"],
  "passed": true,
  "duration_seconds": 21
}
```

## What was not checked

The workflow has not run on GitHub: it starts with the first push of this branch. What was
checked instead:

- `actionlint` finds nothing to complain about in the file: `uvx --from actionlint-py actionlint .github/workflows/ci.yml`.
- The tags of the three actions exist, and the commit of setup-uv is the one of v10.4.2.
- Every shell step ran locally with the script above.

What only GitHub can show: the cache of setup-uv, the upload of the artifacts, the summaries on
the page of the run, and the build of the image for x86-64.

Without Docker the tests of the script run alone:

```bash
uv run pytest      # 8 tests: the summaries, the matrix, the order of the steps
uv run ruff check . && uv run ruff format --check .
uv run ty check
```
