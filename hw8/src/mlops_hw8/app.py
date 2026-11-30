"""HTTP service for the ONNX model: FastAPI and onnxruntime, no torch."""

import os
from pathlib import Path

import numpy as np
import onnxruntime as ort
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

N_FEATURES = 8
DEFAULT_MODEL_PATH = Path("/model/model.onnx")
DEFAULT_MAX_BATCH = 1000
WRONG_WIDTH = f"every row needs {N_FEATURES} numbers"


class Batch(BaseModel):
    """Points to classify: every row holds ``N_FEATURES`` numbers."""

    features: list[list[float]]


class Prediction(BaseModel):
    """A class and its probability for every row of the batch."""

    classes: list[int]
    scores: list[float]


def open_model(path: Path) -> ort.InferenceSession:
    """Open the ONNX file; a missing model is an error at start and not at a request."""
    if not path.is_file():
        raise SystemExit(f"model not found: {path}. Mount it as a volume.")
    return ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])


def create_app(
    model_path: Path, api_key: str = "", max_batch: int = DEFAULT_MAX_BATCH
) -> FastAPI:
    """Build the service around one ONNX file.

    ``api_key`` guards `/predict` when it is not empty, ``max_batch`` limits a batch.
    """
    session = open_model(model_path)
    metadata = session.get_modelmeta().custom_metadata_map
    app = FastAPI(title="blob-classifier")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "model": model_path.name, **metadata}

    @app.post("/predict")
    def predict(
        batch: Batch, x_api_key: str | None = Header(default=None)
    ) -> Prediction:
        if api_key and x_api_key != api_key:
            raise HTTPException(status_code=401, detail="invalid or missing X-API-Key")
        try:
            features = np.asarray(batch.features, dtype=np.float32)
        except ValueError:  # rows of different length
            raise HTTPException(status_code=422, detail=WRONG_WIDTH) from None
        if features.ndim != 2 or features.shape[1] != N_FEATURES:
            raise HTTPException(status_code=422, detail=WRONG_WIDTH)
        if len(features) > max_batch:
            raise HTTPException(
                status_code=413, detail=f"at most {max_batch} rows in one request"
            )
        logits = np.asarray(session.run(None, {"features": features})[0])
        odds = np.exp(logits - logits.max(axis=1, keepdims=True))
        scores = odds / odds.sum(axis=1, keepdims=True)
        return Prediction(
            classes=logits.argmax(axis=1).tolist(), scores=scores.max(axis=1).tolist()
        )

    return app


def create_app_from_env() -> FastAPI:
    """Build the service from the environment.

    ``MODEL_PATH`` and ``MAX_BATCH`` are settings. The key is either in ``API_KEY`` or,
    for Kubernetes and Compose secrets, in the file named by ``API_KEY_FILE``.
    """
    model_path = Path(os.environ.get("MODEL_PATH", str(DEFAULT_MODEL_PATH)))
    max_batch = int(os.environ.get("MAX_BATCH", DEFAULT_MAX_BATCH))
    if os.environ.get("API_KEY_FILE"):
        api_key = Path(os.environ["API_KEY_FILE"]).read_text().strip()
    else:
        api_key = os.environ.get("API_KEY", "")
    return create_app(model_path, api_key, max_batch)
