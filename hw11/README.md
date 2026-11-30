# HW11: ConfigMap, Secret, PVC and ResourceQuota

The service of [HW10](../hw10/) again, but nothing that differs between environments stays
inside the image or in the manifests. Everything lives in its own namespace `mlops`, and a
quota limits what the whole namespace can take.

## What left the image

| Thing | HW10 | HW11 |
| ----- | ---- | ---- |
| settings | defaults of the image | `ConfigMap` `serve-config`: `MODEL_PATH`, `MAX_BATCH` |
| key | none | `Secret` `serve-secret`, not in the repository |
| model | inside the service image, one image per model | `PVC` `model`, filled from a separate model image |
| service image | `blob-serve:1.0.0`, `blob-serve:2.0.0` | `blob-serve:base`, the same everywhere |
| limits | per container | per container and for the whole namespace |

## Manifests

| File | Object | What it does |
| ---- | ------ | ------------ |
| `namespace.yaml` | `Namespace/mlops` | a separate space for everything below |
| `configmap.yaml` | `ConfigMap/serve-config` | settings of the service as key-value pairs |
| `pvc.yaml` | `PVC/model` | a request for 64Mi of storage that outlives the pods |
| `deployment.yaml` | `Deployment/serve` | the service image plus mounts for the volume and the Secret; probes and `preStop` as in HW10 |
| `service.yaml` | `Service/serve` | the permanent name, as in HW10 |
| `quota.yaml` | `ResourceQuota/mlops-quota`, `LimitRange/mlops-defaults` | ceilings for the namespace and defaults for containers |
| `kustomization.yaml` | | lists the files and sets the namespace `mlops` for all of them |

The `Secret` is not in the repository on purpose: it is created from the command line.

### ConfigMap

`envFrom` with `configMapRef` turns every key of `serve-config` into an environment variable
of the container. A pod reads the ConfigMap when it starts, so new settings need a restart of
the pods and not a new image:

```bash
kubectl patch configmap serve-config -n mlops -p '{"data": {"MAX_BATCH": "1"}}'
kubectl rollout restart deployment/serve -n mlops
kubectl rollout status deployment/serve -n mlops
```

A request with two rows is refused from now on:

```
$ curl -s -X POST localhost:8000/predict -H 'X-API-Key: s3cr3t' -H 'Content-Type: application/json' \
    -d '{"features": [[0,0,0,0,0,0,0,0], [1,1,1,1,1,1,1,1]]}'
{"detail":"at most 1 rows in one request"}
```

Start `kubectl port-forward` again after the restart: it is bound to one pod, and the replaced
pods answer for a few more seconds with the old settings.

### Secret

```bash
kubectl create secret generic serve-secret -n mlops --from-literal=api-key=s3cr3t
```

The Deployment mounts the Secret as the file `/etc/serve/secrets/api-key`, and the service
reads it through `API_KEY_FILE`. A mounted file is safer than an environment variable: it does
not show up in `kubectl describe pod` or in the environment of the process. Until the Secret
exists the pods cannot start, and no pod has to be recreated once it appears:

```
$ kubectl apply -k .
...
$ kubectl get pods -n mlops
NAME                     READY   STATUS     RESTARTS   AGE
serve-74c848dd67-fjw9s   0/1     Init:0/1   0          8s
serve-74c848dd67-gn8q2   0/1     Init:0/1   0          8s
$ kubectl get events -n mlops | grep secret
Warning  FailedMount  ...  MountVolume.SetUp failed for volume "api-key" : secret "serve-secret" not found
$ kubectl create secret generic serve-secret -n mlops --from-literal=api-key=s3cr3t
secret/serve-secret created
$ kubectl get pods -n mlops
NAME                     READY   STATUS    RESTARTS   AGE
serve-74c848dd67-fjw9s   1/1     Running   0          15s
serve-74c848dd67-gn8q2   1/1     Running   0          15s
```

Base64 in a Secret is encoding and not encryption, so what protects the key is the access
control of the cluster:

```
$ kubectl get secret serve-secret -n mlops -o jsonpath='{.data.api-key}'
czNjcjN0
$ kubectl get secret serve-secret -n mlops -o jsonpath='{.data.api-key}' | base64 -d
s3cr3t
```

### PVC

The service image has no model. Before the service container, the `initContainer` `model`
runs the model image `blob-model:2.0.0` (6 MB: the ONNX file in busybox) and copies the file
into the volume `model`, unless the volume already holds the same file. The service mounts the
volume read-only at `/models`. The volume outlives the pods: after all of them were deleted,
the new ones came up on the same volume, and a new model is a new model image and one
`kubectl set image`.

```
$ kubectl get pvc model -n mlops          # before the pods were deleted
model   Bound   pvc-75bcb3d4-d726-4f7e-a0af-7807ce21fc2a   64Mi   RWO   standard   47s
$ kubectl delete pod -n mlops -l app=serve --wait=false
$ kubectl get pvc model -n mlops          # after the pods came back
model   Bound   pvc-75bcb3d4-d726-4f7e-a0af-7807ce21fc2a   64Mi   RWO   standard   66s
```

The claim asks for `ReadWriteOnce`. Every replica reads the volume and an init container writes
into it, so `ReadWriteMany` would describe that better, but the StorageClass of a local cluster
(local-path: a directory on the node) supports only `ReadWriteOnce`. With `ReadWriteMany` the
claim stayed `Pending` and the pods never started:

```
Warning  ProvisioningFailed  persistentvolumeclaim/model  failed to provision volume with
        StorageClass "standard": NodePath only supports ReadWriteOnce and ReadWriteOncePod
        (1.22+) access modes
```

`ReadWriteOnce` limits a volume to one node and not to one pod, so all replicas of a local
cluster use it. Network storage (NFS, EFS, CephFS) allows `ReadWriteMany` and with it replicas
on several nodes.

### ResourceQuota

| Resource of the namespace | Limit |
| ------------------------- | ----- |
| pods | 10 |
| `requests.cpu` / `requests.memory` | 500m / 512Mi |
| `limits.cpu` / `limits.memory` | 2 / 1Gi |
| `PersistentVolumeClaims` | 2 |

One pod counts as 100m / 64Mi requested and 500m / 256Mi at most: an init container does not
add to the pod, the larger of it and the service container counts. The limits allow four such
pods; a fifth is refused. The `LimitRange` gives default requests and limits to a container
that declares none, because next to such a quota every container has to state them.

```
$ kubectl scale deployment/serve -n mlops --replicas=5
$ kubectl get pods -n mlops --no-headers | awk '{print $3}' | sort | uniq -c
   4 Running
$ kubectl get events -n mlops --field-selector reason=FailedCreate | tail -1
Warning  FailedCreate  ...  Error creating: pods "serve-659d7c6855-snmkv" is forbidden: exceeded quota:
        mlops-quota, requested: limits.cpu=500m,limits.memory=256Mi, used: limits.cpu=2,
        limits.memory=1Gi, limited: limits.cpu=2,limits.memory=1Gi
$ kubectl describe quota -n mlops
Name:                   mlops-quota
Namespace:              mlops
Resource                Used   Hard
--------                -----  ----
limits.cpu              2      2
limits.memory           1Gi    1Gi
persistentvolumeclaims  1      2
pods                    4      10
requests.cpu            400m   500m
requests.memory         256Mi  512Mi
```

## Usage

```bash
# images: the service image from HW8 and one model image
cd ../hw8
uv run python -m mlops_hw8.export --out ../hw11/models/2.0.0/model.onnx
docker build -f docker/serve.Dockerfile -t blob-serve:base .
cd ../hw11 && docker build -t blob-model:2.0.0 .

kubectl apply -k .
kubectl create secret generic serve-secret -n mlops --from-literal=api-key=s3cr3t
kubectl rollout status deployment/serve -n mlops
kubectl get all,pvc,quota,limitrange -n mlops

kubectl port-forward -n mlops svc/serve 8000:80 &
curl -s localhost:8000/health
curl -s -X POST localhost:8000/predict -H 'X-API-Key: s3cr3t' -H 'Content-Type: application/json' \
  -d '{"features": [[0,0,0,0,0,0,0,0], [1,1,1,1,1,1,1,1]]}'
curl -s -X POST localhost:8000/predict -H 'Content-Type: application/json' \
  -d '{"features": [[0,0,0,0,0,0,0,0]]}'      # 401: no key

kubectl scale deployment/serve -n mlops --replicas=5   # four pods start, the fifth hits the quota
kubectl get events -n mlops --field-selector reason=FailedCreate
kubectl describe quota -n mlops

kubectl delete -k .
```

The three requests:

```
{"status":"ok","model":"model.onnx","val_accuracy":"0.9412"}
{"classes":[1,1],"scores":[0.9512457251548767,0.9971814155578613]}
{"detail":"invalid or missing X-API-Key"}
```

Without a cluster the manifests can be rendered and checked against the schemas:

```bash
kubectl kustomize . | uvx kubernetes-validate -k 1.33.0 --strict /dev/stdin
```

## The same in Docker Compose

`compose.yaml` runs the same separation on one machine:

| Kubernetes | Docker Compose | In `compose.yaml` |
| ---------- | -------------- | ----------------- |
| `ConfigMap` | `env_file` | `config.env` with `MODEL_PATH` and `MAX_BATCH` |
| `Secret` | `secrets` | the file `secrets/api_key` arrives at `/run/secrets/api_key` |
| `PVC` with an init container | a named volume and a one-shot service | `model` fills the volume, `serve` reads it |
| `resources` | `deploy.resources.limits` | 0.5 CPU and 256M for the service |

```bash
cp secrets/api_key.example secrets/api_key
docker compose up --build -d
docker compose ps -a
docker compose down -v
```

```
$ docker compose ps -a
SERVICE   STATE     STATUS
model     exited    Exited (0) 2 seconds ago
serve     running   Up 2 seconds

$ curl -s localhost:8000/health
{"status":"ok","model":"model.onnx","val_accuracy":"0.9412"}
```
