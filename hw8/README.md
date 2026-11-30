# HW8: Docker images and Docker Compose

The [HW7](../hw7/) pipeline packed into two [Docker](https://docs.docker.com/) images of different
composition. One trains a model and exports it to ONNX, the other serves the ONNX file without
PyTorch. [Docker Compose](https://docs.docker.com/compose/) chains them through a shared volume.

## Images

| Image | Dockerfile | Inside | Size |
| ----- | ---------- | ------ | ---- |
| `blob-train:latest` | `docker/train.Dockerfile` | group `train` of `pyproject.toml`: PyTorch, the ONNX exporter | 1.56 GB |
| `blob-serve:base` | `docker/serve.Dockerfile` | group `serve`: FastAPI, uvicorn, onnxruntime | 467 MB |

Both start from `python:3.13-slim`, take uv from `ghcr.io/astral-sh/uv` and install exactly what
`uv.lock` pins (`uv sync --frozen`). The dependencies are split into groups, so the serving image
has no PyTorch. PyTorch comes from the CPU-only index: the training image carries no CUDA.

```bash
docker build -f docker/train.Dockerfile -t blob-train:latest .
docker build -f docker/serve.Dockerfile -t blob-serve:base .
docker run --rm blob-serve:base python -c "import importlib.util; print(importlib.util.find_spec('torch'))"
# None
```

## Layer cache

Docker reuses a layer while its inputs are the same. Both Dockerfiles copy `pyproject.toml` and
`uv.lock` first, install the dependencies second and copy the source code only after that.
A change in the code leaves the dependency layer alone:

```
#11 [5/9] RUN ... uv sync --frozen --no-dev --group train --no-install-project
#11 CACHED
#13 [7/9] COPY src ./src
#13 DONE 0.0s
```

The uv download cache is a BuildKit cache mount (`--mount=type=cache`), so a rebuilt dependency
layer does not download the wheels again.

## Model as a volume

The serving image has no model. The service reads `/model/model.onnx`, and the file gets there
as a mount. The same image serves any model: a new model is a new file in the volume, not a new image.

```bash
uv run python -m mlops_hw8.export                 # train on the host: model/model.onnx

docker run --rm blob-serve:base
# model not found: /model/model.onnx. Mount it as a volume.

docker run --rm -p 8000:8000 -v "$(pwd)/model:/model:ro" blob-serve:base
curl -s localhost:8000/health
# {"status":"ok","model":"model.onnx","val_accuracy":"0.9412"}
curl -s -X POST localhost:8000/predict -H 'Content-Type: application/json' \
  -d '{"features": [[0,0,0,0,0,0,0,0], [1,1,1,1,1,1,1,1]]}'
# {"classes":[1,1],"scores":[0.951,0.997]}
```

The training image does the same inside a container: `docker run --rm -v model:/model blob-train:latest`.

## Settings

| Variable | Default | Meaning |
| -------- | ------- | ------- |
| `MODEL_PATH` | `/model/model.onnx` | where the service reads the model |
| `API_KEY` | empty | if set, `/predict` requires the header `X-API-Key` |
| `API_KEY_FILE` | unset | the key is read from this file instead of `API_KEY` |
| `MAX_BATCH` | `1000` | the largest number of rows in one request |

An empty `API_KEY` leaves `/predict` open. `API_KEY_FILE` is for secrets that arrive as files:
Kubernetes and Docker Compose mount them that way. The service takes about 90 MB of memory
under load.

## Docker Compose

`compose.yaml` runs the whole chain: `train` writes the model into the named volume `model`,
and `serve` starts after `train` exits successfully and mounts the volume read-only.

| Compose feature | Where it is used |
| --------------- | ---------------- |
| `build`, `image` | both services are built from the Dockerfiles |
| `volumes` | the named volume `model`: writable for `train`, read-only for `serve` |
| `depends_on` with `condition` | `serve` waits until `train` completes successfully |
| `healthcheck` | `serve` becomes `healthy` when `/health` answers |
| `profiles`, bind mounts | in `compose.dev.yaml`: development mode |
| override file | `compose.dev.yaml` is merged over `compose.yaml` with `-f` |

```bash
docker compose -f compose.yaml up --build -d   # train, then serve on http://localhost:8000
docker compose -f compose.yaml ps
# SERVICE   STATE     STATUS                    PORTS
# serve     running   Up 1 minute (healthy)     0.0.0.0:8000->8000/tcp
# train     exited    Exited (0) 1 minute ago
docker compose -f compose.yaml logs train
# /model/model.onnx: val_accuracy=0.941, ONNX differs from PyTorch by at most 1.9e-06
docker compose -f compose.yaml down -v        # remove the containers and the volume

docker compose -f compose.yaml -f compose.dev.yaml up -d   # development mode
docker compose -f compose.yaml -f compose.dev.yaml down
```

In development mode nothing is trained in a container: `train` is behind a profile, the model
comes from `./model` on the host, `./src` is mounted into the container and uvicorn reloads
the service on every change.

## Tests

The service is tested against a real ONNX file made by the exporter: `/health`, `/predict`,
the API key from a variable and from a file, and the limits on the rows of a batch.

```bash
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check . && uv run ty check
```
