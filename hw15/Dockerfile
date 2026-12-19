# Airflow with the DAG and the package of HW15. The UI listens on 8080; the data folder
# is a volume, so the files of the days survive the container.
FROM apache/airflow:2.11.0-python3.12

# The uv of the image is older than the one that wrote uv.lock.
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /home/airflow/.local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    BLOB_DATA_DIR=/opt/airflow/data

# The dependencies of the lock file, without the development tools, in the environment of
# the image; then the package itself.
COPY pyproject.toml uv.lock README.md ./
RUN uv export --frozen --no-dev --no-emit-project --no-hashes -o requirements.txt \
    && uv pip install --no-cache -r requirements.txt

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY dags ./dags
COPY examples ./examples
RUN uv pip install --no-cache --no-deps .

# The folder of the volume, owned by the user of the image: a new volume takes the owner
# of the folder it is mounted over, and the airflow user has to write into it.
RUN mkdir /opt/airflow/data
