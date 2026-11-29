"""Stage 1: train with the settings from params.yaml, log the run, save metrics."""

import json
import os
from pathlib import Path

import mlflow
import yaml

from mlops_hw6.experiment import build
from mlops_hw6.train import evaluate, train

PARAMS = Path("params.yaml")
METRICS = Path("metrics/train.json")
EXPERIMENT = "blob-classifier"
# DVC runs queued experiments in a temporary copy of the project, so the runs go
# to a tracking server (`mlflow server`) and not to a file inside the project.
TRACKING_URI = os.environ.get("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000")


def fit(settings: dict) -> dict[str, float]:
    """Train with the settings, log the run to MLflow and return the final metrics."""
    setup = build(settings)
    mlflow.set_tracking_uri(TRACKING_URI)

    def log_epoch(epoch: int, loss: float) -> None:
        """Log the state after an epoch: train loss and accuracy on both sets."""
        mlflow.log_metric("train_loss", loss, step=epoch)
        train_accuracy = evaluate(setup.model, setup.train_eval_loader)
        mlflow.log_metric("train_accuracy", train_accuracy, step=epoch)
        mlflow.log_metric(
            "val_accuracy", evaluate(setup.model, setup.val_loader), step=epoch
        )

    run_name = (
        f"h{settings['hidden_dim']} b{settings['num_blocks']} lr{settings['lr']:g}"
    )
    mlflow.set_experiment(EXPERIMENT)
    with mlflow.start_run(run_name=run_name):
        mlflow.log_params(settings)
        # DVC sets DVC_EXP_NAME inside `dvc exp run`; a plain `dvc repro` has no name.
        mlflow.set_tag("dvc_experiment", os.environ.get("DVC_EXP_NAME", ""))
        history = train(
            setup.model,
            setup.train_loader,
            epochs=settings["epochs"],
            lr=settings["lr"],
            on_epoch=log_epoch,
        )
    return {
        "train_loss": round(history[-1], 4),
        "train_accuracy": round(evaluate(setup.model, setup.train_eval_loader), 4),
        "val_accuracy": round(evaluate(setup.model, setup.val_loader), 4),
    }


def main() -> None:
    settings = yaml.safe_load(PARAMS.read_text())["train"]
    metrics = fit(settings)
    METRICS.parent.mkdir(exist_ok=True)
    METRICS.write_text(json.dumps(metrics, indent=2) + "\n")


if __name__ == "__main__":
    main()
