"""Predict with the registered ONNX model: no torch, only onnxruntime and MLflow."""

import importlib.util
from pathlib import Path

import mlflow
import numpy as np
import onnxruntime as ort

NAME = "blob-classifier"
ALIAS = "champion"


def main() -> None:
    if importlib.util.find_spec("torch") is not None:
        raise SystemExit("Run this script in an environment without torch.")

    version = mlflow.MlflowClient().get_model_version_by_alias(NAME, ALIAS)
    model_uri = f"models:/{NAME}@{ALIAS}"
    model_dir = Path(mlflow.artifacts.download_artifacts(model_uri))
    session = ort.InferenceSession(
        str(model_dir / "model.onnx"), providers=["CPUExecutionProvider"]
    )
    metadata = session.get_modelmeta().custom_metadata_map

    features = (
        np.random.default_rng(0).normal(scale=3.0, size=(5, 8)).astype(np.float32)
    )
    logits = np.asarray(session.run(None, {"features": features})[0])
    odds = np.exp(logits - logits.max(axis=1, keepdims=True))
    probabilities = odds / odds.sum(axis=1, keepdims=True)

    print(
        f"{model_uri} is version {version.version}: "
        f"run {metadata['mlflow_run_id']}, val_accuracy {metadata['val_accuracy']}"
    )
    for row in probabilities:
        print(f"class {row.argmax()}  confidence {row.max():.2f}")


if __name__ == "__main__":
    main()
