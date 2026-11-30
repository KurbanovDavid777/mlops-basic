"""Run one training configuration and log everything about it to MLflow."""

import argparse

import mlflow
import torch

from mlops_hw7.data import (
    make_dataloader,
    make_synthetic_dataset,
    split_dataset,
)
from mlops_hw7.model import MLPClassifier
from mlops_hw7.train import evaluate, train

EXPERIMENT = "blob-classifier"
N_FEATURES = 8
N_CLASSES = 3
N_SAMPLES = 256
NOISE = 2.5  # the blobs overlap, so the settings actually matter


def parse_args() -> argparse.Namespace:
    """Settings of the run; every one of them is logged as an MLflow param."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lr", type=float, default=1e-2)
    parser.add_argument("--epochs", type=int, default=10)
    parser.add_argument("--hidden-dim", type=int, default=32)
    parser.add_argument("--num-blocks", type=int, default=2)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--seed", type=int, default=0)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    torch.manual_seed(args.seed)

    dataset = make_synthetic_dataset(
        n_samples=N_SAMPLES, n_features=N_FEATURES, n_classes=N_CLASSES, noise=NOISE
    )
    train_set, val_set = split_dataset(dataset)
    shuffled = make_dataloader(train_set, batch_size=args.batch_size, seed=args.seed)
    # Evaluating on a shuffled loader would consume its generator and change the
    # batch order of the next epochs, so train accuracy uses a fixed order.
    ordered = make_dataloader(train_set, batch_size=args.batch_size, shuffle=False)
    val_loader = make_dataloader(val_set, shuffle=False)
    model = MLPClassifier(
        in_features=N_FEATURES,
        hidden_dim=args.hidden_dim,
        num_classes=N_CLASSES,
        num_blocks=args.num_blocks,
    )

    def log_epoch(epoch: int, loss: float) -> None:
        """Log the state after an epoch: train loss and accuracy on both sets."""
        mlflow.log_metric("train_loss", loss, step=epoch)
        mlflow.log_metric("train_accuracy", evaluate(model, ordered), step=epoch)
        mlflow.log_metric("val_accuracy", evaluate(model, val_loader), step=epoch)

    run_name = f"h{args.hidden_dim} b{args.num_blocks} lr{args.lr:g}"
    mlflow.set_experiment(EXPERIMENT)
    with mlflow.start_run(run_name=run_name) as run:
        mlflow.log_params(vars(args))
        train(model, shuffled, epochs=args.epochs, lr=args.lr, on_epoch=log_epoch)
        # The network itself, not an exported graph: the ONNX export needs the module.
        mlflow.pytorch.log_model(
            model,
            name="model",
            input_example=val_set.tensors[0][:4].numpy(),
            serialization_format="pickle",
        )
        val_accuracy = evaluate(model, val_loader)

    print(f"run {run.info.run_id}: val_accuracy={val_accuracy:.3f}")


if __name__ == "__main__":
    main()
