"""Register the exported ONNX model: a version number and an alias in MLflow."""

import mlflow
from mlflow.entities.model_registry import ModelVersion
from mlflow.exceptions import MlflowException

from mlops_hw7.export import best_run_id

NAME = "blob-classifier"
ALIAS = "champion"


def accuracy(run_id: str | None) -> float:
    """Validation accuracy of the run behind a model version; -1 if it is unknown."""
    if run_id is None:
        return -1.0
    return mlflow.get_run(run_id).data.metrics["val_accuracy"]


def register(run_id: str) -> str:
    """Register the ONNX model of the run; return its version number."""
    client = mlflow.MlflowClient()
    for version in client.search_model_versions(f"name='{NAME}' AND run_id='{run_id}'"):
        return version.version
    return mlflow.register_model(f"runs:/{run_id}/onnx", NAME).version


def all_versions(client: mlflow.MlflowClient) -> list[ModelVersion]:
    """All versions of the model, oldest first (search results come without aliases)."""
    found = client.search_model_versions(f"name='{NAME}'")
    oldest_first = sorted(found, key=lambda mv: int(mv.version))
    return [client.get_model_version(NAME, mv.version) for mv in oldest_first]


def main() -> None:
    run_id = best_run_id()
    version = register(run_id)

    # The alias belongs to the best version; it moves only if the new one is not worse.
    client = mlflow.MlflowClient()
    try:
        holder = client.get_model_version_by_alias(NAME, ALIAS)
    except MlflowException:
        holder = None
    if holder is None or accuracy(run_id) >= accuracy(holder.run_id):
        client.set_registered_model_alias(NAME, ALIAS, version)

    print(f"{NAME}@{ALIAS} = version {version}")
    for mv in all_versions(client):
        aliases = ", ".join(mv.aliases) or "-"
        accuracy_of = accuracy(mv.run_id)
        print(f"version {mv.version}  {aliases:<8}  val_accuracy={accuracy_of:.3f}")
        print(f"         run {mv.run_id}")


if __name__ == "__main__":
    main()
