# HW12: A check of the ConfigMap, Secret, PVC and quota

The configuration of [HW11](../hw11/) with a script that proves it does what it promises.
The script deploys it into a namespace of its own, `hw12-check`, with an API key generated
at every run, runs nine checks, and deletes the namespace with everything in it. The results
are printed and written to `hw12.json`.

## What the script does

| Step | What happens |
| ---- | ------------ |
| prepare | refuses to start without the cluster or without the images `blob-serve:base` and `blob-model:2.0.0`; deletes a namespace left by an interrupted run |
| deploy | renders `../hw11` with `kubectl kustomize`, moves every object but the Namespace into `hw12-check`, applies it |
| key | generates a key with `secrets.token_urlsafe(24)` and creates the Secret from it through stdin, so the key is never on a command line |
| check | runs the nine checks below, each with a timeout on every call to the cluster |
| clean up | deletes the namespace in a `finally` block, also after a failed or interrupted run |

## Checks

| Check | What has to hold |
| ----- | ---------------- |
| pods wait for the Secret | right after `apply` both pods exist and neither is ready: the volume `api-key` cannot be mounted |
| the same pods start once it exists | after `kubectl create secret` both pods are ready and no pod was recreated |
| the service answers on its name | `GET /health` through the Service returns the good model |
| a request without the key gets 401 | `POST /predict` with two rows and no `X-API-Key` |
| a request with the key gets 200 | the same request with the generated key returns two classes |
| the key is a file, not an environment variable | `/etc/serve/secrets/api-key` holds the key; `printenv` in the pod does not |
| MAX_BATCH from the ConfigMap limits a request | after `MAX_BATCH=1` and a restart the pod sees the new value: two rows get 413, one row 200 |
| the PVC and the model survive the pods | after all pods are deleted the claim has the same UID, and the model file in the volume has the same SHA-256, which is the one inside `blob-model:2.0.0` |
| the quota stops the fifth pod | with `--replicas=5` four pods are ready and the fifth is refused with `exceeded quota` |

## Usage

Docker and the cluster have to run (here the Kubernetes built into Docker Desktop), and the
two images have to exist: `blob-serve:base` from [HW8](../hw8/README.md#usage) and
`blob-model:2.0.0` from [HW11](../hw11/README.md#usage).

```bash
cd hw12
uv sync --group dev
uv run python -m mlops_hw12.check
```

The run of 2026-12-18, on Kubernetes 1.36.1:

```
$ uv run python -m mlops_hw12.check
pods wait for the Secret                         ok   2 pods not ready: MountVolume.SetUp failed for volume "api-key" : secret "serve-secret" not found
the same pods start once it exists               ok   2 of 2 pods ready, none recreated
the service answers on its name                  ok   GET /health -> 200 {"status":"ok","model":"model.onnx","val_accuracy":"0.9412"}
a request without the key gets 401               ok   POST /predict with two rows, no key -> 401 {"detail":"invalid or missing X-API-Key"}
a request with the key gets 200                  ok   POST /predict with two rows and the key -> 200 {"classes":[1,1],"scores":[0.9512457251548767,0.9971814155578613]}
the key is a file, not an environment variable   ok   /etc/serve/secrets/api-key holds the key, the environment does not
MAX_BATCH from the ConfigMap limits a request    ok   MAX_BATCH=1 in the pod; two rows -> 413 {"detail":"at most 1 rows in one request"}, one row -> 200 {"classes":[1],"scores":[0.9512457251548767]}
the PVC and the model survive the pods           ok   2 new pods on the PVC ce3bc3c4-66f8...; the model 5654de82809aa49a... before and after, as in blob-model:2.0.0
the quota stops the fifth pod                    ok   4 of 5 pods ready, limits.cpu 2 of 2 used; event: exceeded quota: mlops-quota, requested: limits.cpu=500m,limits.memory=256Mi, used: limits.cpu=2,limits.memory=1Gi, limited: limits.cpu=2,limits.memory=1Gi
9 of 9 checks passed, 64 s
results: /Users/davidkurbanov/Desktop/PROJECTS/mlops/hw12/hw12.json
```

A check that finds something else ends with `FAILED` and its detail, and the exit code is 1.
When a call to the cluster itself fails, the run stops there: the checks after it cannot say
anything, and the namespace is still deleted.

`hw12.json` holds the same run for a report: the cluster, the two images, every check with
its detail, whether the namespace is gone, and the duration:

```json
{
  "homework": "hw12",
  "namespace": "hw12-check",
  "cluster": {"context": "docker-desktop", "version": "v1.36.1"},
  "checks": [{"name": "a request without the key gets 401", "passed": true, "detail": "..."}],
  "namespace_deleted": true,
  "passed": true,
  "duration_seconds": 64
}
```

Two options: `--namespace` for another name and `--output` for another file.

## How it works

**The namespace.** The manifests of HW11 name the namespace `mlops`. The script renders them
and rewrites `metadata.namespace` of every object, except the Namespace object itself, which
it leaves out. Nothing in `hw11/` changes, and the check never touches the `mlops` namespace.

**The requests.** They go through `kubectl port-forward service/serve` on a free local port.
A port-forward belongs to one pod, so every request opens a new one: a tunnel that was opened
before a rollout still leads to a pod that is about to go away.

**The waiting.** Nothing sleeps for a fixed time. The script polls the cluster until the
event or the pod count it expects is there, and every call has a timeout.

Without a cluster the script still has its tests:

```bash
uv run pytest      # 4 tests: the rewritten manifests, requests against a local server
uv run ruff check . && uv run ruff format --check .
uv run ty check
```
