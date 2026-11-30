# HW10: Kubernetes Deployment and Service

The serving image of [HW8](../hw8/) on Kubernetes: a Deployment keeps three copies of the service
running, a Service gives them one permanent name, and a new version is rolled out and rolled back
without a lost request.

## Images

Here the model is inside the application image, one image per model version. The `Dockerfile`
adds one model to the model-free runtime `blob-serve:base` from HW8.

```bash
cd ../hw8  # the exporter lives there
uv run python -m mlops_hw8.export --lr 0.001 --hidden-dim 8 --out ../hw10/models/1.0.0/model.onnx
uv run python -m mlops_hw8.export --out ../hw10/models/2.0.0/model.onnx
cd ../hw10
docker build --build-arg MODEL_VERSION=1.0.0 -t blob-serve:1.0.0 .
docker build --build-arg MODEL_VERSION=2.0.0 -t blob-serve:2.0.0 .
```

Version 1.0.0 holds the weak model and 2.0.0 the good one. `/health` tells which model a pod
serves, so it is the marker of the rollout:

| Image | Answer of `/health` |
| ----- | ------------------- |
| `blob-serve:1.0.0` | `{"status":"ok","model":"model.onnx","val_accuracy":"0.7451"}` |
| `blob-serve:2.0.0` | `{"status":"ok","model":"model.onnx","val_accuracy":"0.9412"}` |

The cluster must see the images. Docker Desktop takes them from the local image store by itself;
with kind run `kind load docker-image blob-serve:1.0.0 blob-serve:2.0.0`, with minikube
`minikube image load`. The Deployment sets `imagePullPolicy: IfNotPresent`: the images are on
the node and not in a registry.

## Manifests

| File | Object | What it does |
| ---- | ------ | ------------ |
| `deployment.yaml` | `Deployment/serve` | keeps 3 replicas, replaces a lost pod, rolls a new image out gradually |
| `service.yaml` | `Service/serve` | one permanent name `serve` and port 80 for all the pods |
| `kustomization.yaml` | | lists both, so `kubectl apply -k .` deploys them together |

Settings of the Deployment:

| Setting | Value | Why |
| ------- | ----- | --- |
| `spec.replicas` | 3 | the number of pods the controller keeps alive |
| `rollingUpdate.maxUnavailable` | 0 | during a rollout there are never fewer than three ready pods |
| `rollingUpdate.maxSurge` | 1 | and at most four pods exist at the same time |
| `readinessProbe` | `GET /health` | a pod receives traffic only after its model is loaded |
| `lifecycle.preStop` | `sleep 5` | a pod that is being removed keeps answering until the Service no longer routes to it |
| `livenessProbe` | `GET /health` | a stuck container is restarted |
| `resources` | 64Mi / 50m requested, 256Mi / 500m at most | the service needs about 90 MB |

The Service selects the pods by the label `app: serve`. Each matching pod becomes an endpoint,
and other workloads in the cluster use the name `serve` (or `serve.<namespace>.svc.cluster.local`)
instead of the pod IPs that change with every pod.

## Usage

```bash
kubectl apply -k .
kubectl rollout status deployment/serve
kubectl get pods -o wide
kubectl get endpointslices -l kubernetes.io/service-name=serve

kubectl port-forward svc/serve 8000:80 &   # the Service on http://localhost:8000
curl -s localhost:8000/health
curl -s -X POST localhost:8000/predict -H 'Content-Type: application/json' \
  -d '{"features": [[0,0,0,0,0,0,0,0], [1,1,1,1,1,1,1,1]]}'
```

Checked on Docker Desktop with Kubernetes 1.36:

```
$ kubectl get pods -o wide
NAME                     READY   STATUS    RESTARTS   AGE   IP
serve-84bdbc869c-8jzbz   1/1     Running   0          3s    10.244.0.50
serve-84bdbc869c-9bwg6   1/1     Running   0          3s    10.244.0.52
serve-84bdbc869c-dzxm7   1/1     Running   0          3s    10.244.0.51

$ curl -s localhost:8000/health
{"status":"ok","model":"model.onnx","val_accuracy":"0.7451"}
$ curl -s -X POST localhost:8000/predict -H 'Content-Type: application/json' \
    -d '{"features": [[0,0,0,0,0,0,0,0], [1,1,1,1,1,1,1,1]]}'
{"classes":[1,1],"scores":[0.4615066945552826,0.43813133239746094]}
```

Without a cluster the manifests can be rendered and checked against the schemas:

```bash
kubectl kustomize . | uvx kubernetes-validate -k 1.33.0 --strict /dev/stdin
```

### Replicas

```bash
kubectl scale deployment/serve --replicas=5
kubectl delete pod -l app=serve --wait=false   # the Deployment starts a new pod at once
kubectl get pods
```

After the scale there are five pods. The deleted one is replaced: in the listing below
`serve-84bdbc869c-px8mg` is three seconds old.

```
NAME                     READY   STATUS        RESTARTS   AGE
serve-84bdbc869c-8jzbz   1/1     Terminating   0          10s
serve-84bdbc869c-9bwg6   1/1     Running       0          10s
serve-84bdbc869c-bkmq6   1/1     Running       0          6s
serve-84bdbc869c-dzxm7   1/1     Running       0          10s
serve-84bdbc869c-gn642   1/1     Running       0          6s
serve-84bdbc869c-px8mg   1/1     Running       0          3s
```

### Permanent name

A client inside the cluster needs no pod IP: `serve` resolves to the address of the Service,
which stays the same while pods come and go.

```bash
kubectl run load --image=blob-serve:base --restart=Never -- sleep 3600   # a client pod
kubectl get pods -l app=serve -o custom-columns=POD:.metadata.name,IP:.status.podIP --no-headers
kubectl exec load -- python -c "import socket; print(socket.gethostbyname('serve'))"
kubectl exec load -- python -c "import urllib.request; print(urllib.request.urlopen('http://serve/health').read().decode())"
```

```
serve-84bdbc869c-9bwg6   10.244.0.52
serve-84bdbc869c-bkmq6   10.244.0.53
serve-84bdbc869c-dzxm7   10.244.0.51
10.96.75.98
{"status":"ok","model":"model.onnx","val_accuracy":"0.7451"}
```

### Rollout and rollback

The requests have to come from inside the cluster: `kubectl port-forward` sticks to one pod and
ends together with it. The `load` pod sends 300 requests to the Service, one every 0.2 seconds,
while the image changes:

```bash
watch() {  # 300 requests, one line per answer, into the file given as the argument
  kubectl exec load -- python -u -c '
import time, urllib.request
for _ in range(300):
    try:
        answer = urllib.request.urlopen("http://serve/health", timeout=2)
        print(answer.read().decode(), answer.status, flush=True)
    except OSError as error:
        print("error", repr(error), flush=True)
    time.sleep(0.2)' > "$1" 2>&1
}

watch /tmp/rollout.log &
kubectl set image deployment/serve serve=blob-serve:2.0.0
kubectl rollout status deployment/serve
wait
grep -c error /tmp/rollout.log                              # 0
grep -o '"val_accuracy":"[0-9.]*"' /tmp/rollout.log | uniq -c
```

Every request got an answer; for a few seconds both models answered, then only the new one:

```
     31 "val_accuracy":"0.7451"
      3 "val_accuracy":"0.9412"
      1 "val_accuracy":"0.7451"
      1 "val_accuracy":"0.9412"
      5 "val_accuracy":"0.7451"
      4 "val_accuracy":"0.9412"
      1 "val_accuracy":"0.7451"
      1 "val_accuracy":"0.9412"
      1 "val_accuracy":"0.7451"
      1 "val_accuracy":"0.9412"
      1 "val_accuracy":"0.7451"
      2 "val_accuracy":"0.9412"
      1 "val_accuracy":"0.7451"
      1 "val_accuracy":"0.9412"
      1 "val_accuracy":"0.7451"
    245 "val_accuracy":"0.9412"
```

The rollback goes the same way back:

```bash
watch /tmp/rollback.log &
kubectl rollout undo deployment/serve
kubectl rollout status deployment/serve
wait
grep -c error /tmp/rollback.log
```

The same two measurements with the rollback and one more rollout gave 300 answers and 0 errors
each. The revisions and the image of each one:

```bash
kubectl rollout history deployment/serve
kubectl rollout history deployment/serve --revision=1
kubectl delete pod/load
kubectl delete -k .
```

```
$ kubectl rollout history deployment/serve          # after the rollout
REVISION  CHANGE-CAUSE
1         <none>
2         <none>

$ kubectl rollout history deployment/serve --revision=1
deployment.apps/serve with revision #1
Pod Template:
  Containers:
   serve:
    Image:  blob-serve:1.0.0

$ kubectl rollout history deployment/serve          # after the rollback: a new revision 3
REVISION  CHANGE-CAUSE
2         <none>
3         <none>
```

`maxUnavailable: 0` and the readiness probe keep three ready pods, but they do not cover the
moment when a pod is removed. Two things happen at once then: the service closes its port as
soon as it gets `SIGTERM`, and the Service stops routing to that pod a moment later. Without
the `preStop` pause the same rollout lost the requests that arrived in that gap: 7 of the first
39 in one run and 4 of 300 in another. With the pause of five seconds, six rollouts in a row
had no lost request out of 1800.
