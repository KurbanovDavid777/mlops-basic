import shutil
from typing import Any

import pytest

from mlops_hw14 import check
from mlops_hw14.check import CHART, KINDS, RELEASE, rendered

if not shutil.which("helm"):
    pytest.skip("helm is not installed", allow_module_level=True)


def one(objects: list[dict[str, Any]], kind: str) -> dict[str, Any]:
    """The one object of a kind that the chart renders."""
    (found,) = [document for document in objects if document["kind"] == kind]
    return found


def pod_spec(objects: list[dict[str, Any]]) -> dict[str, Any]:
    return one(objects, "Deployment")["spec"]["template"]


def test_the_chart_renders_every_object_with_the_same_name() -> None:
    objects = rendered("mlops")

    assert sorted(document["kind"] for document in objects) == sorted([*KINDS, "Pod"])
    assert one(objects, "ConfigMap")["metadata"]["name"] == "blob-serve-config"
    assert (
        one(objects, "PersistentVolumeClaim")["metadata"]["name"] == "blob-serve-model"
    )


def test_the_objects_find_each_other() -> None:
    """The Service selects the pods, the pods read the ConfigMap and mount the claim."""
    objects = rendered("mlops")
    template = pod_spec(objects)
    labels = one(objects, "Service")["spec"]["selector"]

    assert all(
        template["metadata"]["labels"][key] == value for key, value in labels.items()
    )
    container, init = (
        template["spec"]["containers"][0],
        template["spec"]["initContainers"][0],
    )
    assert container["envFrom"][0]["configMapRef"]["name"] == "blob-serve-config"
    assert container["volumeMounts"][0]["mountPath"] == "/models"
    volumes = {volume["name"]: volume for volume in template["spec"]["volumes"]}
    assert volumes["model"]["persistentVolumeClaim"]["claimName"] == "blob-serve-model"
    assert volumes["api-key"]["secret"]["secretName"] == "serve-secret"
    assert init["volumeMounts"][0]["mountPath"] == "/models"


def test_the_defaults_are_those_of_hw11() -> None:
    objects = rendered("mlops")
    deployment = one(objects, "Deployment")
    container = pod_spec(objects)["spec"]["containers"][0]

    assert deployment["spec"]["replicas"] == 2
    assert deployment["spec"]["strategy"]["rollingUpdate"] == {
        "maxSurge": 1,
        "maxUnavailable": 0,
    }
    assert container["image"] == "blob-serve:base"
    assert container["lifecycle"]["preStop"]["exec"]["command"] == ["sleep", "5"]
    assert container["readinessProbe"]["httpGet"] == {"path": "/health", "port": 8000}
    assert container["resources"]["limits"] == {"cpu": "500m", "memory": "256Mi"}
    assert one(objects, "ConfigMap")["data"] == {
        "MODEL_PATH": "/models/model.onnx",
        "MAX_BATCH": "1000",
    }
    assert one(objects, "ResourceQuota")["spec"]["hard"]["limits.cpu"] == "2"


def test_values_land_in_the_objects() -> None:
    objects = rendered(
        "mlops",
        "--set",
        "replicaCount=3",
        "--set",
        "config.maxBatch=7",
        "--set",
        "model.tag=1.0.0",
        "--set",
        "persistence.size=128Mi",
        "--set",
        "image.tag=ci",
        "--set",
        "resources.limits.cpu=1",
    )
    deployment = one(objects, "Deployment")
    container = pod_spec(objects)["spec"]["containers"][0]

    assert deployment["spec"]["replicas"] == 3
    assert one(objects, "ConfigMap")["data"]["MAX_BATCH"] == "7"
    assert pod_spec(objects)["spec"]["initContainers"][0]["image"] == "blob-model:1.0.0"
    assert one(objects, "PersistentVolumeClaim")["spec"]["resources"]["requests"] == {
        "storage": "128Mi"
    }
    assert container["image"] == "blob-serve:ci"
    assert container["resources"]["limits"] == {"cpu": 1, "memory": "256Mi"}


def test_changed_settings_change_the_checksum_and_not_the_name() -> None:
    before = pod_spec(rendered("mlops"))
    after = pod_spec(rendered("mlops", "--set", "config.maxBatch=1"))

    checksums = (
        before["metadata"]["annotations"]["checksum/config"],
        after["metadata"]["annotations"]["checksum/config"],
    )
    assert checksums[0] != checksums[1]
    assert (
        one(rendered("mlops", "--set", "config.maxBatch=1"), "ConfigMap")["metadata"][
            "name"
        ]
        == "blob-serve-config"
    )


def test_the_quota_can_be_left_out() -> None:
    objects = rendered("mlops", "--set", "quota.enabled=false")
    kinds = {document["kind"] for document in objects}

    assert not {"ResourceQuota", "LimitRange"} & kinds
    assert set(KINDS) - {"ResourceQuota", "LimitRange"} <= kinds


def test_the_namespace_is_not_part_of_the_chart() -> None:
    """The namespace comes from --create-namespace and not from the chart."""
    kinds = {document["kind"] for document in rendered("mlops")}

    assert "Namespace" not in kinds


def test_the_test_pod_asks_the_service() -> None:
    pod = one(rendered("mlops"), "Pod")

    assert pod["metadata"]["annotations"]["helm.sh/hook"] == "test"
    assert (
        "labels" not in pod["metadata"]
    )  # it must not become an endpoint of the Service
    assert f"http://{RELEASE}-serve:80" in pod["spec"]["containers"][0]["args"][0]
    assert pod["spec"]["volumes"][0]["secret"]["secretName"] == "serve-secret"


def test_the_release_name_is_part_of_the_names() -> None:
    assert check.SERVICE == f"{RELEASE}-serve"
    assert CHART.name == "blob-serve" and CHART.is_dir()
