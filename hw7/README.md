# HW7: model registry and ONNX export

The [HW5](../hw5/) pipeline extended with an export to [ONNX](https://onnx.ai/) and the
[MLflow Model Registry](https://mlflow.org/docs/latest/ml/model-registry/): the model gets a
version and an alias, and its ONNX file runs without PyTorch.

## Steps

| Step | Command | Description |
| ---- | ------- | ----------- |
| train | `python -m mlops_hw7.track --lr ...` | trains and logs the run and the PyTorch model to MLflow, as in HW5 |
| export | `python -m mlops_hw7.export` | takes the run with the best `val_accuracy`, saves it as `model/model.onnx`, checks it against PyTorch, logs the ONNX file to the same run |
| register | `python -m mlops_hw7.register` | registers the ONNX model of the best run as a new version and moves the alias to it |
| predict | `python src/mlops_hw7/predict.py` | loads `models:/blob-classifier@champion` and predicts with onnxruntime |

## ONNX

- One file with the weights inside. Input `features` (`batch x 8`), output `logits`
  (`batch x 3`): the batch size is dynamic.
- The file carries the id of its run and its validation accuracy as metadata.
- `export` compares the logits of ONNX and PyTorch on the validation set and fails
  if they differ by more than `1e-4`.
- The logged model lists only `mlflow`, `onnxruntime` and `numpy` as requirements.

## Registry

Registered model `blob-classifier`: every version is the ONNX file of one run.

- An alias is a name that points to one version, so `models:/blob-classifier@champion`
  always means the current best model.
- `register` moves the alias to a new version only if its validation accuracy is not lower.
- Registering the same run again does not create a second version.

## Usage

```bash
uv sync
uv run python -m mlops_hw7.track --lr 0.001 --hidden-dim 8  # candidate 1
uv run python -m mlops_hw7.export
uv run python -m mlops_hw7.register                          # version 1
uv run python -m mlops_hw7.track                             # candidate 2
uv run python -m mlops_hw7.export
uv run python -m mlops_hw7.register                          # version 2, the alias moves to it
uv run mlflow ui                                             # http://127.0.0.1:5000

# an isolated environment with MLflow and onnxruntime, without torch
uv run --isolated --no-project --with mlflow --with onnxruntime \
  python src/mlops_hw7/predict.py
uv run ruff check . && uv run ruff format --check . && uv run ty check
```

## Result

`export` for the second candidate:

```
run 3c0c966159a54fb780261ff42933c66e: val_accuracy=0.941, ONNX differs from PyTorch by at most 1.9e-06
```

`register` after both candidates:

```
blob-classifier@champion = version 2
version 1  -         val_accuracy=0.745
         run 4c00a910671e456c823a3ff45f98477a
version 2  champion  val_accuracy=0.941
         run 3c0c966159a54fb780261ff42933c66e
```

`predict.py` in the isolated environment:

```
models:/blob-classifier@champion is version 2: run 3c0c966159a54fb780261ff42933c66e, val_accuracy 0.9412
class 1  confidence 1.00
class 0  confidence 0.85
class 1  confidence 1.00
class 1  confidence 1.00
class 1  confidence 1.00
```
