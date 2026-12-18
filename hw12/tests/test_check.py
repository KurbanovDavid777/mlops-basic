import shutil
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import yaml

from mlops_hw12.check import HW11, in_namespace, request

MANIFESTS = """\
apiVersion: v1
kind: Namespace
metadata:
  name: mlops
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: serve-config
  namespace: mlops
data:
  MAX_BATCH: "1000"
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: serve
spec:
  template:
    spec:
      containers:
        - name: serve
          image: blob-serve:base
"""


def test_in_namespace_moves_every_object_but_the_namespace() -> None:
    documents = list(yaml.safe_load_all(in_namespace(MANIFESTS, "hw12-check")))

    assert [document["kind"] for document in documents] == ["ConfigMap", "Deployment"]
    assert all(
        document["metadata"]["namespace"] == "hw12-check" for document in documents
    )
    assert documents[0]["data"] == {"MAX_BATCH": "1000"}


def test_the_manifests_of_hw11_render_into_another_namespace() -> None:
    """The real configuration of HW11: rendered, moved, and without its Namespace."""
    if not shutil.which("kubectl"):
        pytest.skip("kubectl is not installed")
    from mlops_hw12 import cluster

    documents = list(
        yaml.safe_load_all(
            in_namespace(cluster.run("kustomize", str(HW11)), "hw12-check")
        )
    )

    assert sorted(document["kind"] for document in documents) == [
        "ConfigMap",
        "Deployment",
        "LimitRange",
        "PersistentVolumeClaim",
        "ResourceQuota",
        "Service",
    ]
    deployment = next(d for d in documents if d["kind"] == "Deployment")
    volumes = deployment["spec"]["template"]["spec"]["volumes"]
    assert {volume["name"] for volume in volumes} == {"model", "api-key"}
    assert volumes[1]["secret"]["secretName"] == "serve-secret"


class Handler(BaseHTTPRequestHandler):
    """Answers 200 with a JSON body, or the status in the path."""

    def do_GET(self) -> None:
        status = 200 if self.path == "/ok" else int(self.path.strip("/"))
        self.send_response(status)
        self.end_headers()
        self.wfile.write(b'{"detail": "answer"}')

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def server() -> Iterator[int]:
    """A local HTTP server; the fixture yields its port."""
    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield int(httpd.server_port)
    httpd.shutdown()
    httpd.server_close()


def test_request_returns_the_status_of_a_refused_request(server: int) -> None:
    assert request(server, "/ok") == (200, '{"detail": "answer"}')
    assert request(server, "/401") == (401, '{"detail": "answer"}')
    assert request(server, "/413") == (413, '{"detail": "answer"}')


def test_hw11_folder_is_the_one_next_to_hw12() -> None:
    assert HW11 == Path(__file__).resolve().parents[2] / "hw11"
    assert (HW11 / "deployment.yaml").is_file()
