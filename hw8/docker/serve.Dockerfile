# Serving image: FastAPI and onnxruntime, no PyTorch.
# The model is not inside the image: mount it at /model.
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
    uv sync --frozen --no-dev --group serve --no-install-project

# The source code: a change here reuses the dependency layer.
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --group serve

ENV PATH="/app/.venv/bin:$PATH"
USER 10001
EXPOSE 8000
CMD ["uvicorn", "mlops_hw8.app:create_app_from_env", "--factory", "--host", "0.0.0.0", "--port", "8000"]
