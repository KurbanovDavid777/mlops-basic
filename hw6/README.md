# HW6: experiment queue and profiling with DVC

The [HW5](../hw5/) pipeline (training with MLflow logging) as a [DVC](https://dvc.org/) pipeline
with a queue of experiments and a stage that profiles a training run.

## Pipeline

| Stage | Command | Description |
| ----- | ------- | ----------- |
| `train` | `python -m mlops_hw6.fit` | trains with the settings from `params.yaml`, logs the run to MLflow, writes `metrics/train.json` |
| `profile` | `python -m mlops_hw6.profile` | measures time and memory of a longer training run, writes `profile/report.md` and `metrics/profile.json` |

The settings live in `params.yaml`, and `dvc.lock` stores the exact values of the last run.
The profiled training uses the same model and learning rate as `train`, but for
`profile.epochs` epochs on `profile.n_samples` samples: more work than in `train`, so the
timings are stable.

## Experiment queue

```bash
uv sync
uv run mlflow server  # tracking server and UI on http://127.0.0.1:5000
uv run dvc repro      # pipeline with the settings from params.yaml

uv run dvc exp run --queue -n lr-0.001  -S train.lr=0.001
uv run dvc exp run --queue -n lr-0.1    -S train.lr=0.1
uv run dvc exp run --queue -n wide      -S train.hidden_dim=128
uv run dvc exp run --queue -n deep      -S train.num_blocks=4
uv run dvc exp run --queue -n batch-256 -S train.batch_size=256
uv run dvc queue status       # five experiments are waiting
uv run dvc exp run --run-all  # run them one by one
uv run dvc exp show --only-changed   # changed settings next to metrics, time and memory
uv run dvc exp apply lr-0.001        # copy the results of an experiment into the workspace
uv run ruff check . && uv run ruff format --check . && uv run ty check
```

`-S` overrides a setting for one experiment; `params.yaml` in the workspace is not touched.

The tracking server is needed because DVC runs a queued experiment in a temporary copy of the
project: a run logged to a local file would disappear together with that copy. Every MLflow run
gets the tag `dvc_experiment` with the name of the experiment. An experiment whose inputs were
already run before is restored from the DVC cache instead of training again, so it logs nothing.

## Profiler

`profile/report.md` answers two questions about one training run:

- where the time goes: the top functions by internal time (`cProfile`)
- where the memory goes: resident memory after the imports, the dataset and every epoch,
  and the peak of the whole process (`psutil`, `resource.getrusage`)

`metrics/profile.json` holds `train_time_s` and `peak_rss_mb`, so time and memory appear in
`dvc exp show` next to the quality metrics.

## Result

`dvc exp show --only-changed` after the queue:

```
| Experiment              | Created   | State   | Executor   | train_loss   | train_accuracy   | val_accuracy   | train_time_s   | peak_rss_mb   | train.lr   | train.hidden_dim   | train.num_blocks   | train.batch_size   |
|-------------------------|-----------|---------|------------|--------------|------------------|----------------|----------------|---------------|------------|--------------------|--------------------|--------------------|
| workspace               | -         | -       | -          | 0.0907       | 0.9902           | 0.9412         | 0.794          | 295.5         | 0.01       | 32                 | 2                  | 32                 |
| hw6-profiling           | 06:18 PM  | -       | -          | 0.0907       | 0.9902           | 0.9412         | 0.698          | 293.8         | 0.01       | 32                 | 2                  | 32                 |
| ├── 036829f [batch-256] | 06:19 PM  | Success | Dvc-task   | 0.1095       | 0.9659           | 0.9412         | 0.454          | 298           | 0.01       | 32                 | 2                  | 256                |
| ├── 13ae118 [deep]      | 06:19 PM  | Success | Dvc-task   | 0.0943       | 0.9707           | 0.9216         | 0.86           | 293.1         | 0.01       | 32                 | 4                  | 32                 |
| ├── 56c12bb [wide]      | 06:19 PM  | Success | Dvc-task   | 0.1152       | 0.9805           | 0.9412         | 0.85           | 294.7         | 0.01       | 128                | 2                  | 32                 |
| ├── b2b6168 [lr-0.1]    | 06:19 PM  | Success | Dvc-task   | 0.881        | 0.9268           | 0.8235         | 0.764          | 295.6         | 0.1        | 32                 | 2                  | 32                 |
| └── eca5340 [lr-0.001]  | 06:19 PM  | Success | Dvc-task   | 0.1132       | 0.9659           | 0.9412         | 0.805          | 297.2         | 0.001      | 32                 | 2                  | 32                 |
```

The report of the default settings, shortened:

```
| Measure        | Value |
| Training time  | 0.79 s |
| Peak memory    | 295 MB |

   ncalls  tottime  cumtime  filename:lineno(function)
     1025    0.122    0.122    {method 'run_backward' of 'torch._C._EngineBase' objects}
     1025    0.063    0.152    adam.py:348(_single_tensor_adam)
    98310    0.028    0.028    dataset.py:206(<genexpr>)
     6150    0.025    0.025    {built-in method torch._C._nn.linear}
     1025    0.016    0.016    {built-in method torch._C._nn.cross_entropy_loss}

| Step               | Memory, MB | Change, MB |
| imports            | 201        | +201       |
| dataset and model  | 204        | +3         |
| epoch 1            | 295        | +91        |
| epoch 5            | 295        | +0         |
```

- Time: the backward pass and the Adam step take about half of it; the rest is split between
  the forward pass, loading the batches and the bookkeeping of `nn.Module`. The `batch-256`
  experiment confirms it: seven times fewer optimizer steps make training 1.7 times faster.
- Memory: two thirds are the framework itself, the rest is allocated during the first epoch.
  The model size hardly matters at this scale, and nothing grows from epoch to epoch.
