from pathlib import Path

import pytest
import torch
from fastapi.testclient import TestClient

from mlops_hw8.app import create_app, create_app_from_env
from mlops_hw8.export import to_onnx
from mlops_hw8.model import MLPClassifier

N_FEATURES = 8
N_CLASSES = 3
KEY = {"X-API-Key": "secret"}


@pytest.fixture
def model_path(tmp_path: Path) -> Path:
    """A small exported model."""
    torch.manual_seed(0)
    model = MLPClassifier(in_features=N_FEATURES, hidden_dim=16, num_classes=N_CLASSES)
    to_onnx(model, tmp_path / "model.onnx", {"val_accuracy": "0.5"})
    return tmp_path / "model.onnx"


@pytest.fixture
def client(model_path: Path) -> TestClient:
    """The service around the model that answers only with the key."""
    return TestClient(create_app(model_path, api_key="secret"))


def test_health_reports_the_model(client: TestClient) -> None:
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["model"] == "model.onnx"
    assert body["val_accuracy"] == "0.5"


def test_predict_returns_a_class_and_a_score_per_row(client: TestClient) -> None:
    rows = [[0.0] * N_FEATURES, [1.0] * N_FEATURES]
    response = client.post("/predict", json={"features": rows}, headers=KEY)

    assert response.status_code == 200
    body = response.json()
    assert len(body["classes"]) == len(rows) == len(body["scores"])
    assert all(0 <= c < N_CLASSES for c in body["classes"])
    assert all(0.0 <= s <= 1.0 for s in body["scores"])


def test_predict_requires_the_key(client: TestClient) -> None:
    body = {"features": [[0.0] * N_FEATURES]}
    assert client.post("/predict", json=body).status_code == 401
    wrong = {"X-API-Key": "wrong"}
    assert client.post("/predict", json=body, headers=wrong).status_code == 401


def test_predict_rejects_rows_of_wrong_width(client: TestClient) -> None:
    too_wide = {"features": [[0.0] * (N_FEATURES + 1)]}
    ragged = {"features": [[0.0] * N_FEATURES, [0.0] * 3]}
    assert client.post("/predict", json=too_wide, headers=KEY).status_code == 422
    assert client.post("/predict", json=ragged, headers=KEY).status_code == 422


def test_predict_rejects_a_batch_over_the_limit(model_path: Path) -> None:
    client = TestClient(create_app(model_path, max_batch=2))
    body = {"features": [[0.0] * N_FEATURES] * 3}
    assert client.post("/predict", json=body).status_code == 413


def test_key_can_come_from_a_file(
    model_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_file = tmp_path / "api_key"
    key_file.write_text("from-file\n")
    monkeypatch.setenv("MODEL_PATH", str(model_path))
    monkeypatch.setenv("API_KEY_FILE", str(key_file))
    monkeypatch.delenv("API_KEY", raising=False)
    client = TestClient(create_app_from_env())

    body = {"features": [[0.0] * N_FEATURES]}
    assert client.post("/predict", json=body).status_code == 401
    headers = {"X-API-Key": "from-file"}
    assert client.post("/predict", json=body, headers=headers).status_code == 200
