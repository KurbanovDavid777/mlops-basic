# HW5: experiment tracking with MLflow

The [HW4](../hw4/) pipeline with every training run logged to [MLflow](https://mlflow.org/).

## What a run leaves in MLflow

| Kind | Content |
| ---- | ------- |
| params | `lr`, `epochs`, `hidden_dim`, `num_blocks`, `batch_size`, `seed`: the whole command line |
| metrics | `train_loss`, `train_accuracy`, `val_accuracy` for every epoch |
| model | the trained network, loadable with `mlflow.pytorch.load_model("runs:/<run_id>/model")` |

The data is the Gaussian blobs of HW4 with more noise (2.5 instead of 0.5), so that the
settings really change the result. The last 20% of the samples are a validation set.

## Layout

- `src/mlops_hw5/track.py` - trains with the given settings and logs the run
- `src/mlops_hw5/compare.py` - collects all runs of the experiment into a table
- `mlflow.db` / `mlruns/` - local tracking store: metadata and artifacts (git-ignored)

## Usage

```bash
uv sync
uv run python -m mlops_hw5.track --lr 0.001 --hidden-dim 8
uv run python -m mlops_hw5.track --lr 0.001
uv run python -m mlops_hw5.track                    # defaults: lr 0.01, hidden_dim 32
uv run python -m mlops_hw5.track --lr 0.1
uv run python -m mlops_hw5.track --lr 0.1 --hidden-dim 128
uv run python -m mlops_hw5.compare                  # settings and metrics of all runs
uv run mlflow ui                                    # http://127.0.0.1:5000
uv run ruff check . && uv run ruff format --check . && uv run ty check
```

## Result

Output of `compare` after the five runs above, best validation accuracy first:

```
| run            |    lr |   epochs |   hidden_dim |   num_blocks |   batch_size |   seed |   train_loss |   train_accuracy |   val_accuracy |
|:---------------|------:|---------:|-------------:|-------------:|-------------:|-------:|-------------:|-----------------:|---------------:|
| h32 b2 lr0.01  | 0.010 |       10 |           32 |            2 |           32 |      0 |        0.091 |            0.990 |          0.941 |
| h32 b2 lr0.001 | 0.001 |       10 |           32 |            2 |           32 |      0 |        0.113 |            0.966 |          0.941 |
| h32 b2 lr0.1   | 0.100 |       10 |           32 |            2 |           32 |      0 |        0.881 |            0.927 |          0.824 |
| h8 b2 lr0.001  | 0.001 |       10 |            8 |            2 |           32 |      0 |        0.636 |            0.741 |          0.745 |
| h128 b2 lr0.1  | 0.100 |       10 |          128 |            2 |           32 |      0 |      449.480 |            0.795 |          0.686 |
```

The table shows what the settings do:

- a narrow network with a small learning rate underfits: the loss stays at 0.6
- a learning rate of 0.1 is too high: the loss stops falling, and for a wide network it explodes
