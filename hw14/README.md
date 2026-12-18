# HW14: The service as a Helm chart

The configuration of [HW11](../hw11/) as a Helm chart, `helm/blob-serve`. One command installs
the quota, the claim, the ConfigMap, the Deployment and the Service; the values decide the
images, the number of replicas, the size of the claim, the model version, the batch limit and
the resources. The Secret is created outside the chart, and a change of the ConfigMap updates
the pods thanks to a checksum annotation.

## The chart

| File | Object | What it does |
| ---- | ------ | ------------ |
| `Chart.yaml`, `values.yaml` | | the name and version of the chart, and every value with its default |
| `templates/quota.yaml` | `ResourceQuota`, `LimitRange` | the ceilings of the namespace and the defaults for a container that declares none |
| `templates/configmap.yaml` | `ConfigMap` | `MODEL_PATH` and `MAX_BATCH` |
| `templates/pvc.yaml` | `PersistentVolumeClaim` | the claim that holds the model file |
| `templates/deployment.yaml` | `Deployment` | the init container with the model image, the service container, probes and `preStop` as in HW10, and the annotation `checksum/config` |
| `templates/service.yaml` | `Service` | one permanent name and port 80 for the pods |
| `templates/tests/test-serve.yaml` | `Pod` with the hook `test` | the pod of `helm test` |
| `templates/NOTES.txt` | | what `helm install` prints about the Secret |

The objects are named after the release: after `helm install blob ...` they are `blob-serve`,
`blob-serve-config`, `blob-serve-model`, `blob-serve-quota` and `blob-serve-defaults`.

### values.yaml

| Value | Default | What it changes |
| ----- | ------- | --------------- |
| `image.repository`, `image.tag` | `blob-serve`, `base` | the service image |
| `model.repository`, `model.tag` | `blob-model`, `2.0.0` | the image that holds the model file; the tag is the model version |
| `replicaCount` | 2 | the number of pods |
| `persistence.size`, `persistence.accessModes` | 64Mi, `ReadWriteOnce` | the claim |
| `config.modelPath`, `config.maxBatch` | `/models/model.onnx`, 1000 | the ConfigMap, and with its checksum every pod |
| `resources` | 100m / 64Mi requested, 500m / 256Mi at most | the service container |
| `modelResources` | 10m / 16Mi requested, 100m / 64Mi at most | the init container |
| `quota.enabled`, `quota.hard` | `true`, the limits of HW11 | the ceilings of the namespace |
| `service.port`, `service.type` | 80, `ClusterIP` | the Service |
| `secret.name` | `serve-secret` | the Secret that is created outside the chart |
| `preStopSeconds`, `probes` | 5, `GET /health` every 2 s | how a pod is removed and checked |

The defaults are the configuration of HW11; `test-values.yaml` in this folder changes two of
them for the upgrade below.

### The checksum annotation

The ConfigMap keeps one name from release to release. A pod reads it when it starts, so new
settings need new pods. The pod template of the Deployment carries the annotation

```yaml
checksum/config: {{ include (print $.Template.BasePath "/configmap.yaml") . | sha256sum }}
```

the hash of the ConfigMap as it is rendered. When `config` changes in the values, the hash
changes with it, the pod template is a different one, and the rollout replaces the pods. In the
check below `MAX_BATCH=1` moved the checksum from `45d5bd66` to `6c2459eb`, and every pod was
a new one.

### The Secret is created separately

The chart has no Secret, as in HW11. Until it exists the pods stay in `Init:0/1`, and the
notes of the release say how to create it. `secret.name` is the name the Deployment mounts.

### The namespace

The chart has no `Namespace` object either. `helm install -n mlops --create-namespace` creates
the namespace; with a `Namespace` object inside the chart the same command without
`--create-namespace` fails before anything is installed (`namespaces "mlops" not found`). So
`helm uninstall` leaves the namespace behind, with the Secret in it, and
`kubectl delete namespace mlops` removes the rest.

## Usage

`helm` has to be installed (`brew install helm`), and the cluster has to see the images
`blob-serve:base` from [HW8](../hw8/README.md#usage), `blob-model:2.0.0` from
[HW11](../hw11/README.md#usage) and, for another model below, `blob-serve:1.0.0` from
[HW10](../hw10/README.md#images).

### Install

```bash
cd hw14
helm lint helm/blob-serve
helm template blob helm/blob-serve -n mlops --create-namespace | grep -E '^kind:'
helm install blob helm/blob-serve -n mlops --create-namespace
kubectl get pods -n mlops
kubectl get events -n mlops --field-selector reason=FailedMount | tail -1
kubectl create secret generic serve-secret -n mlops --from-literal=api-key=s3cr3t
kubectl rollout status deployment/blob-serve -n mlops
```

```
$ helm lint helm/blob-serve
1 chart(s) linted, 0 chart(s) failed

$ helm template blob helm/blob-serve -n mlops --create-namespace | grep -E '^kind:'
kind: ResourceQuota
kind: LimitRange
kind: ConfigMap
kind: PersistentVolumeClaim
kind: Service
kind: Deployment
kind: Pod

$ helm install blob helm/blob-serve -n mlops --create-namespace
NAME: blob
NAMESPACE: mlops
STATUS: deployed
REVISION: 1
DESCRIPTION: Install complete
NOTES:
blob-serve is installed in the namespace mlops.

The Secret is not part of the chart, and the pods wait for it:

  kubectl create secret generic serve-secret -n mlops --from-literal=api-key=<key>

$ kubectl get pods -n mlops
NAME                          READY   STATUS     RESTARTS   AGE
blob-serve-664dc7495d-2pvng   0/1     Init:0/1   0          6s
blob-serve-664dc7495d-kqltx   0/1     Init:0/1   0          6s

$ kubectl get events -n mlops --field-selector reason=FailedMount | tail -1
Warning  FailedMount  ...  MountVolume.SetUp failed for volume "api-key" : secret "serve-secret" not found

$ kubectl create secret generic serve-secret -n mlops --from-literal=api-key=s3cr3t
secret/serve-secret created

$ kubectl rollout status deployment/blob-serve -n mlops
deployment "blob-serve" successfully rolled out
```

The `Pod` of the last kind is the test hook, which `helm template` shows too. The objects can
be checked against the schemas of Kubernetes without a cluster:

```bash
helm template blob helm/blob-serve -n mlops | uvx kubernetes-validate -k 1.33.0 --strict /dev/stdin
```

Requests go through a port-forward, as in HW11. It belongs to one pod, so every request here
opens a new one:

```bash
serve() {  # one request to the Service, through a port-forward that ends with it
  kubectl port-forward -n mlops service/blob-serve 8000:80 >/dev/null 2>&1 &
  for _ in {1..20}; do curl -s -o /dev/null localhost:8000/health && break; sleep 0.5; done
  curl -s "$@"; kill %1
}
serve localhost:8000/health
serve -X POST localhost:8000/predict -H 'X-API-Key: s3cr3t' -H 'Content-Type: application/json' \
  -d '{"features": [[0,0,0,0,0,0,0,0], [1,1,1,1,1,1,1,1]]}'
kubectl exec deployment/blob-serve -n mlops -- sha256sum /models/model.onnx
```

```
{"status":"ok","model":"model.onnx","val_accuracy":"0.9412"}
{"classes":[1,1],"scores":[0.9512457251548767,0.9971814155578613]}
5654de82809aa49a7a6c2d77ba3a00b03cbfd77b238dcd74c7394b62114ffabe  /models/model.onnx
```

### Upgrade with other values

`test-values.yaml` sets one replica and `MAX_BATCH: 1`. `helm upgrade` starts from the values
of the chart and the file, not from the last release. The checksum changes, so the two old
pods are replaced:

```bash
helm upgrade blob helm/blob-serve -n mlops -f test-values.yaml
kubectl rollout status deployment/blob-serve -n mlops
kubectl get pods -n mlops
serve -X POST localhost:8000/predict -H 'X-API-Key: s3cr3t' -H 'Content-Type: application/json' \
  -d '{"features": [[0,0,0,0,0,0,0,0], [1,1,1,1,1,1,1,1]]}'
```

```
NAME                          READY   STATUS    RESTARTS   AGE
blob-serve-65465ff968-gqr9m   1/1     Running   0          14s
{"detail":"at most 1 rows in one request"}
```

### Another model version

The model image is a value too. `blob-serve:1.0.0` of HW10 holds the weak model at the same
path as a model image, so it works as one: the init container finds another file in the volume
and puts the new model there.

```bash
helm upgrade blob helm/blob-serve -n mlops --set model.repository=blob-serve --set model.tag=1.0.0
kubectl rollout status deployment/blob-serve -n mlops
serve localhost:8000/health
kubectl exec deployment/blob-serve -n mlops -- sha256sum /models/model.onnx
```

```
{"status":"ok","model":"model.onnx","val_accuracy":"0.7451"}
f3af71466fa20e529630b4b5dafb49a61ec3320b106ae488c002907d2c970265  /models/model.onnx
```

The values are those of the chart again, apart from the model: two replicas.

### Rollback

```bash
helm rollback blob 1 -n mlops
kubectl rollout status deployment/blob-serve -n mlops
kubectl get pods -n mlops
serve localhost:8000/health
kubectl exec deployment/blob-serve -n mlops -- sha256sum /models/model.onnx
helm history blob -n mlops
```

```
NAME                          READY   STATUS    RESTARTS   AGE
blob-serve-664dc7495d-9269r   1/1     Running   0          18s
blob-serve-664dc7495d-sxk47   1/1     Running   0          14s
{"status":"ok","model":"model.onnx","val_accuracy":"0.9412"}
5654de82809aa49a7a6c2d77ba3a00b03cbfd77b238dcd74c7394b62114ffabe  /models/model.onnx

REVISION  UPDATED                  STATUS     CHART            APP VERSION  DESCRIPTION
1         Fri Dec 18 14:16:00 2026 superseded blob-serve-0.1.0               Install complete
2         Fri Dec 18 14:16:13 2026 superseded blob-serve-0.1.0               Upgrade complete
3         Fri Dec 18 14:16:28 2026 superseded blob-serve-0.1.0               Upgrade complete
4         Fri Dec 18 14:16:47 2026 deployed   blob-serve-0.1.0               Rollback to 1
```

Two pods again, the model file of revision 1 again, and the pod names carry the hash
`664dc7495d` of revision 1: the rollback is a new revision with the pod template of the first.

### helm test

```bash
helm test blob -n mlops
helm uninstall blob -n mlops
kubectl get secret -n mlops
kubectl delete namespace mlops
```

```
TEST SUITE:     blob-serve-test
Last Started:   Fri Dec 18 14:17:06 2026
Last Completed: Fri Dec 18 14:17:11 2026
Phase:          Succeeded

$ helm uninstall blob -n mlops
release "blob" uninstalled

$ kubectl get secret -n mlops
NAME           TYPE     DATA   AGE
serve-secret   Opaque   1      65s
```

The test pod asks the Service for `/health`, sends a request without the key and one with the
key read from the mounted Secret, and passes when the answers are 200, 401 and 200. It carries
no labels: with those of the selector it would become an endpoint of the Service and receive
requests that it cannot answer. It needs room in the quota, and the old pods of a rollout
count until their `preStop` pause is over.

## The check script

The same walk as one command: the release goes into the namespace `hw14-check` with a key
generated at every run, through install, upgrade, another model, rollback and `helm test`,
and the namespace is deleted at the end.

```bash
uv sync --group dev
uv run python -m mlops_hw14.check
```

```
$ uv run python -m mlops_hw14.check
helm lint                                          ok   1 chart(s) linted, 0 chart(s) failed
helm template renders the chart                    ok   7 objects: ConfigMap blob-serve-config, Deployment blob-serve, LimitRange blob-serve-defaults, PersistentVolumeClaim blob-serve-model, Pod blob-serve-test, ResourceQuota blob-serve-quota, Service blob-serve
revision 1: two pods serve the model               ok   2 pods ready, val_accuracy 0.9412; model 5654de82809aa49a... as in blob-model:2.0.0
revision 2: one pod, one row per request           ok   1 new pod, checksum 45d5bd66 -> 6c2459eb; two rows -> 413 {"detail":"at most 1 rows in one request"}, one row -> 200; the model is the same
revision 3: another model image                    ok   model f3af71466fa20e52... as in blob-serve:1.0.0; val_accuracy 0.7451; 2 pods ready
rollback to revision 1                             ok   2 pods ready, val_accuracy 0.9412; the model is 5654de82809aa49a... as after the install; two rows -> 200; checksum 45d5bd66 again
the history of the release                         ok   revisions [1, 2, 3, 4]; the values of revision 4 are those of revision 1
helm test                                          ok   Phase:          Succeeded
8 of 8 checks passed, 66 s
```

At every revision the script compares the model file in the volume with the one inside the
model image of that revision, so the SHA-256 is not only the same before and after: it is the
right one. After every release it waits for the end of the rollout: `helm upgrade --wait`
returns as soon as the new pods answer, and the old ones need the seconds of their `preStop`
pause to go away.

`hw14.json` holds the run: Helm 4.3.3, the cluster, the release and every check with its
detail.

```json
{
  "homework": "hw14",
  "release": "blob",
  "chart": "hw14/helm/blob-serve",
  "helm": "v4.3.3+gcd79a89",
  "namespace": "hw14-check",
  "checks": [{"name": "revision 2: one pod, one row per request", "passed": true, "detail": "..."}],
  "namespace_deleted": true,
  "passed": true,
  "duration_seconds": 66
}
```

Lint and template were run with Helm 4.3.3 and with Helm 3.22.2, the walk on the cluster with
4.3.3. Without a cluster the chart has its tests, on the rendered objects:

```bash
uv run pytest      # 9 tests: what the values change and what stays the same
uv run ruff check . && uv run ruff format --check .
uv run ty check
```
