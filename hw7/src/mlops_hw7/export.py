"""Export the best tracked model to ONNX, check it against PyTorch, log it to MLflow."""

import argparse
import logging
from pathlib import Path

import mlflow
import numpy as np
import onnx
import onnxruntime as ort
import torch
from torch import nn

from mlops_hw7.data import make_synthetic_dataset, split_dataset
from mlops_hw7.track import EXPERIMENT, N_FEATURES, NOISE

ONNX_PATH = Path("model/model.onnx")
TOLERANCE = 1e-4


def best_run_id() -> str:
    """Return the id of the run with the highest validation accuracy."""
    runs = mlflow.search_runs(
        experiment_names=[EXPERIMENT],
        order_by=["metrics.val_accuracy DESC"],
        max_results=1,
    )
    return str(runs.iloc[0]["run_id"])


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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run-id", help="run to export; by default the run with the best val_accuracy"
    )
    args = parser.parse_args()
    # The exporter of torch warns about the missing torchvision at every start.
    logging.getLogger("torch.onnx").setLevel(logging.ERROR)
    run_id = args.run_id or best_run_id()
    val_accuracy = mlflow.get_run(run_id).data.metrics["val_accuracy"]

    model = mlflow.pytorch.load_model(f"runs:/{run_id}/model")
    ONNX_PATH.parent.mkdir(exist_ok=True)
    metadata = {"mlflow_run_id": run_id, "val_accuracy": f"{val_accuracy:.4f}"}
    graph = to_onnx(model, ONNX_PATH, metadata)

    _, val_set = split_dataset(make_synthetic_dataset(noise=NOISE))
    difference = max_difference(model, ONNX_PATH, val_set.tensors[0].numpy())
    if difference > TOLERANCE:
        raise SystemExit(
            f"ONNX and PyTorch disagree: the largest difference is {difference:g}"
        )

    with mlflow.start_run(run_id=run_id):
        mlflow.onnx.log_model(
            graph,
            save_as_external_data=False,
            name="onnx",
            pip_requirements=[
                f"onnxruntime=={ort.__version__}",
                f"numpy=={np.__version__}",
            ],
        )
    print(
        f"run {run_id}: val_accuracy={val_accuracy:.3f}, "
        f"ONNX differs from PyTorch by at most {difference:.1e}"
    )


if __name__ == "__main__":
    main()
