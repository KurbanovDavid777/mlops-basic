"""Collect the runs of the experiment into a table: settings next to metrics."""

import mlflow

from mlops_hw5.track import EXPERIMENT

COLUMNS = {
    "tags.mlflow.runName": "run",
    "params.lr": "lr",
    "params.epochs": "epochs",
    "params.hidden_dim": "hidden_dim",
    "params.num_blocks": "num_blocks",
    "params.batch_size": "batch_size",
    "params.seed": "seed",
    "metrics.train_loss": "train_loss",
    "metrics.train_accuracy": "train_accuracy",
    "metrics.val_accuracy": "val_accuracy",
}


def main() -> None:
    runs = mlflow.search_runs(
        experiment_names=[EXPERIMENT], order_by=["metrics.val_accuracy DESC"]
    )
    table = runs[list(COLUMNS)].rename(columns=COLUMNS)
    print(table.to_markdown(index=False, floatfmt=".3f"))


if __name__ == "__main__":
    main()
