"""Train the model and save it as one ONNX file."""

import argparse
import logging
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
import torch
from torch import nn

from mlops_hw8.data import make_dataloader, make_synthetic_dataset, split_dataset
from mlops_hw8.model import MLPClassifier
from mlops_hw8.train import evaluate, train

N_FEATURES = 8
N_CLASSES = 3
NOISE = 2.5  # the blobs overlap, so the settings actually matter
EPOCHS = 10
TOLERANCE = 1e-4


def parse_args() -> argparse.Namespace:
    """Settings of the training and the output file."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("model/model.onnx"))
    parser.add_argument("--lr", type=float, default=1e-2)
    parser.add_argument("--hidden-dim", type=int, default=32)
    return parser.parse_args()


def to_onnx(model: nn.Module, path: Path, metadata: dict[str, str]) -> onnx.ModelProto:
    """Export the model to ``path`` as one ONNX file and return it with the metadata."""
    model.eval()
    example = torch.randn(1, N_FEATURES)
    torch.onnx.export(
        model,
        (example,),
        str(path),
        input_names=["features"],
        output_names=["logits"],
        dynamic_shapes={"x": {0: "batch"}},
        verbose=False,
        external_data=False,
    )
    graph = onnx.load(path)
    for key, value in metadata.items():
        graph.metadata_props.append(onnx.StringStringEntryProto(key=key, value=value))
    onnx.save(graph, path)
    return graph


def max_difference(model: nn.Module, path: Path, features: np.ndarray) -> float:
    """Largest absolute difference between the PyTorch and the ONNX logits."""
    session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    logits = session.run(None, {"features": features})[0]
    with torch.no_grad():
        reference = model(torch.from_numpy(features)).numpy()
    return float(np.abs(reference - logits).max())


def main() -> None:
    args = parse_args()
    # The exporter of torch warns about the missing torchvision at every start.
    logging.getLogger("torch.onnx").setLevel(logging.ERROR)
    torch.manual_seed(0)

    train_set, val_set = split_dataset(make_synthetic_dataset(noise=NOISE))
    model = MLPClassifier(
        in_features=N_FEATURES, hidden_dim=args.hidden_dim, num_classes=N_CLASSES
    )
    train(model, make_dataloader(train_set), epochs=EPOCHS, lr=args.lr)
    val_accuracy = evaluate(model, make_dataloader(val_set, shuffle=False))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    to_onnx(model, args.out, {"val_accuracy": f"{val_accuracy:.4f}"})
    difference = max_difference(model, args.out, val_set.tensors[0].numpy())
    if difference > TOLERANCE:
        raise SystemExit(
            f"ONNX and PyTorch disagree: the largest difference is {difference:g}"
        )
    print(
        f"{args.out}: val_accuracy={val_accuracy:.3f}, "
        f"ONNX differs from PyTorch by at most {difference:.1e}"
    )


if __name__ == "__main__":
    main()
