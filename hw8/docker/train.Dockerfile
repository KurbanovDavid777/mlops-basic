# Training image: PyTorch and the ONNX exporter.
# It trains a model and writes it to the volume mounted at /model.
FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /uvx /bin/
WORKDIR /app
# ORT_DISABLE_TELEMETRY: onnxruntime would warn at every start that it cannot store its id.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    ORT_DISABLE_TELEMETRY=1

# Dependencies first: this layer is rebuilt only when pyproject.toml or uv.lock change.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --group train --no-install-project

# The source code: a change here reuses the dependency layer.
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --group train

# A named volume takes the owner of this directory, so the unprivileged user can write.
RUN mkdir /model && chown 10001 /model
ENV PATH="/app/.venv/bin:$PATH"
USER 10001
ENTRYPOINT ["python", "-m", "mlops_hw8.export"]
CMD ["--out", "/model/model.onnx"]
