# mlops-basic

Homework assignments for the MLOps course. Each assignment lives in its own folder.

| Folder | Topic | Stack |
| ------ | ----- | ----- |
| [hw1](hw1/) | Project setup and code quality tooling | uv, Ruff, ty, pytest |
| [hw2](hw2/) | Branches and pull request | git, GitHub |
| [hw3](hw3/) | Data versioning and pipelines | DVC, uv |
| [hw4](hw4/) | Tests for a PyTorch pipeline | pytest, PyTorch |
| [hw5](hw5/) | Experiment tracking with MLflow | MLflow, PyTorch |
| [hw6](hw6/) | Experiment queue and profiling | DVC, MLflow, PyTorch |
| [hw7](hw7/) | Model registry and ONNX export | MLflow, ONNX, PyTorch |
| [hw8](hw8/) | Docker images and Docker Compose | Docker, FastAPI, onnxruntime |
| [hw10](hw10/) | Kubernetes Deployment and Service | Kubernetes, kubectl |
| [hw11](hw11/) | ConfigMap, Secret, PVC and ResourceQuota | Kubernetes, Docker Compose |
| [hw12](hw12/) | A check of the ConfigMap, Secret, PVC and quota | Kubernetes, kubectl |
| [hw13](hw13/) | CI/CD with GitHub Actions | GitHub Actions, Docker, pytest |
| [hw14](hw14/) | The service as a Helm chart | Helm, Kubernetes |
| [hw15](hw15/) | An ETL DAG in Apache Airflow | Apache Airflow, pandas, Docker Compose |

## Working with an assignment

Every folder is a self-contained project with its own `README.md` and dependencies:

```bash
cd hw1
uv sync
```
