# Deployments

A local testing area for deploying apps to Kubernetes with [Argo CD](https://argo-cd.readthedocs.io/),
using the app-of-apps pattern:

1. `argocd-manifests/argo-manifest.yaml` is the root Application, applied once. It deploys the
   `helm/argocd-cluster-definitions` chart with `clusters/local.yaml`.
2. That chart renders one Argo CD Application per app the cluster file lists.
3. Each of those deploys `helm/<app>` into a namespace named after it.

```
deployments/
├── kind-cluster.yaml               # local cluster definition
├── argocd-manifests/
│   └── argo-manifest.yaml          # root Application, applied once
└── helm/                           # one Helm chart per app
    ├── argocd-cluster-definitions/ # the app of apps
    │   ├── Chart.yaml
    │   ├── values.yaml             # defaults for every Application (repo, revision, sync policy)
    │   ├── clusters/
    │   │   └── local.yaml          # the apps the local kind cluster runs
    │   └── templates/
    │       └── applications.yaml   # one Application per listed app
    ├── inventory-system/           # our own chart
    │   ├── Chart.yaml
    │   ├── values.yaml             # defaults every environment shares
    │   ├── values/
    │   │   ├── local.yaml          # kind: bundled Postgres, development mode (deployed)
    │   │   └── production.yaml     # example real environment
    │   └── templates/
    │       ├── deployment.yaml     # API, with Flyway migrations as init containers
    │       ├── service.yaml
    │       ├── configmap.yaml      # non-secret settings from values
    │       ├── ingress.yaml        # off unless ingress.enabled
    │       └── postgres.yaml       # local-only Postgres, off unless postgres.enabled
    └── alloy/, grafana/, loki/, prometheus/, tempo/
        ├── Chart.yaml              # wraps the upstream chart as a dependency
        ├── values.yaml             # our settings, under the upstream chart's name
        └── values/local.yaml       # kind: sizes, local password
```

Each app is deployed with `values.yaml` and then `values/local.yaml` (set in
`clusters/local.yaml`); a later file wins key by key. The upstream charts need no `templates/`: Argo CD runs `helm dependency build` and
renders them from their own repositories (`charts/` and `Chart.lock` are git-ignored).

## Start a local cluster

Needs Docker, [kind](https://kind.sigs.k8s.io/) and `kubectl`.

```sh
kind create cluster --config deployments/kind-cluster.yaml
kubectl create namespace argocd
kubectl apply -n argocd --server-side -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml
kubectl -n argocd rollout status deploy/argocd-server
kubectl apply -f deployments/argocd-manifests/argo-manifest.yaml
```

Publish the Argo CD UI on NodePort 30443, which `kind-cluster.yaml` maps to port 8443, and get
the admin password:

```sh
kubectl -n argocd patch svc argocd-server -p '{"spec":{"type":"NodePort","ports":[{"port":443,"nodePort":30443}]}}'
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d
```

Then browse to <https://localhost:8443> (on a VM, its IP) and sign in as `admin`.

| URL | What |
| --- | --- |
| <https://localhost:8443> | Argo CD |
| <http://localhost:3000> | Grafana (`admin` / `local-grafana`) |
| <http://localhost:8000> | Inventory-System API and back office |

The port mappings only take effect when the cluster is created. For a cluster made before them,
recreate it: `kind delete cluster --name toolkit`, then run the steps above again. Argo CD deploys whatever is on
Toolkit's `main` branch, so push a change there to see it sync.

## Inventory-System

The Argo CD app renders the chart with `values.yaml` and then `values/local.yaml`. Locally that
gives you everything in the cluster, with nothing to create by hand:

1. A Postgres StatefulSet, set up with Inventory-System's `app/database/init.sql` (the
   `catalogue` and `stock` databases and the `inventory_api` login), plus a Secret with the
   same public local passwords as Inventory-System's `compose.yaml`.
2. Init containers in the API pod that run Flyway `migrate` on both databases, from the SQL
   files baked into the app image, so the schema always matches the image you deploy. Flyway
   locks each database, so several replicas starting at once is safe.
3. The API and UI container (`ghcr.io/shoaiblatif22/inventory-system:latest`), checked by
   `/health` (liveness) and `/ready` (readiness: both databases reachable).

```sh
kubectl -n inventory-system get pods   # wait for 1/1
```

Then open <http://localhost:8000> (API docs at `/docs`, back office at `/back-office/products`).
It's a NodePort (30800) that `kind-cluster.yaml` maps to port 8000 on your machine, so no
port-forward is needed; on a VM, use the VM's IP instead of localhost.

To load the demo shop, pipe Inventory-System's seed into the database pod:

```sh
kubectl -n inventory-system exec -i inventory-system-postgres-0 -- \
  psql -U postgres -d catalogue < app/database/seed/demo-shop.sql   # run from Inventory-System
```

The tag `latest` doesn't change the pod spec, so Argo CD won't restart pods for a new image.
Run `kubectl -n inventory-system rollout restart deploy/inventory-system-api`, or pin a commit
SHA tag (CI pushes one per run) in a values file and push.

### Custom deployments

Every setting lives in `values.yaml`; an environment file only lists what it changes.

| Value | What it does |
| --- | --- |
| `image.registry`, `image.repository`, `image.tag`, `image.pullPolicy` | Which image to run. Pin a SHA tag outside local. |
| `imagePullSecrets` | Pull secrets for a private registry, e.g. `[{name: ghcr-pull}]`. |
| `replicaCount`, `resources` | Scale and CPU/memory requests and limits. |
| `config` | Non-secret env vars (via the ConfigMap), e.g. `APP_ENV`. |
| `env`, `envFrom` | Extra env vars or whole ConfigMaps/Secrets, in Kubernetes form. |
| `existingSecret` | Your Secret with the database settings (keys below). |
| `migrations.enabled`, `migrations.image` | Turn off or change the Flyway step. |
| `ingress.*` | Serve on a host name through an ingress controller, optionally with TLS. |
| `service.type`, `service.port` | How the API is exposed inside the cluster. |
| `postgres.enabled` | The throwaway local database. Never in a real environment. |
| `telemetry.otlpEndpoint`, `telemetry.serviceName`, `telemetry.logLevel` | Where the API sends OpenTelemetry traces, metrics and logs (Alloy by default; empty turns it off), its service name and log level. |

For a real environment, create the Secret by hand (it never goes in git), then deploy with
`values/production.yaml`:

```sh
kubectl create namespace inventory-production
kubectl -n inventory-production create secret generic inventory-system-env \
  --from-literal=CATALOGUE_DATABASE_URL='postgresql+psycopg://inventory_api:<password>@<host>/catalogue' \
  --from-literal=STOCK_DATABASE_URL='postgresql+psycopg://inventory_api:<password>@<host>/stock' \
  --from-literal=CATALOGUE_FLYWAY_URL='jdbc:postgresql://<host>:5432/catalogue' \
  --from-literal=STOCK_FLYWAY_URL='jdbc:postgresql://<host>:5432/stock' \
  --from-literal=FLYWAY_USER='<schema owner>' --from-literal=FLYWAY_PASSWORD='<password>'
```

The database server must already have the roles and databases from `init.sql` (everything but
its last block; create the `inventory_api` login with your own password). Edit
`values/production.yaml` (tag, host, TLS secret), then add `clusters/production.yaml` listing
`inventory-system` with `valueFiles: [values.yaml, values/production.yaml]`, and point that
cluster's copy of `argo-manifest.yaml` at it. Check what a values file renders with:

```sh
helm template inventory-system deployments/helm/inventory-system \
  -f deployments/helm/inventory-system/values/production.yaml
```

## Observability

Logs, traces and metrics for everything in the cluster. Each component is a wrapper chart in
`helm/<component>/` around the upstream chart, in its own namespace (`alloy`, `tempo`, `loki`,
`prometheus`, `grafana`), sized for one kind node in `values/local.yaml`.

```
app (OpenTelemetry SDK) --OTLP--> Alloy --traces--> Tempo   --+
                                        --logs----> Loki    --+--> Grafana
                                        --metrics-> Prometheus+
every other pod's stdout ---------> Alloy --logs--> Loki
```

| Component | Chart | What it does |
| --- | --- | --- |
| Alloy | `grafana/alloy` | The one collector. Receives OTLP on `alloy.alloy:4317` (gRPC) and `:4318` (HTTP), and tails the stdout of every pod. |
| Tempo | `grafana/tempo` 1.22.0 (Tempo 2.7.2) | Stores traces (24 hours, local disk). Pinned because Tempo 2.8+ needs an x86-64-v2 CPU; see `helm/tempo/Chart.yaml`. |
| Loki | `grafana-community/loki` | Stores logs (3 days, single binary on local disk). OTLP attributes such as `trace_id` are kept as structured metadata. |
| Prometheus | `prometheus-community/prometheus` | Scrapes the cluster and receives the apps' OTLP metrics that Alloy remote-writes (3 days). |
| Grafana | `grafana-community/grafana` | Prometheus, Loki and Tempo set up as data sources and linked: a trace opens its logs, a log line opens its trace. Ships an Inventory-System dashboard in the Toolkit folder. |

Open Grafana at <http://localhost:3000> (NodePort 30300, mapped by `kind-cluster.yaml`; on a VM,
use the VM's IP). Sign in as `admin` with the public local password `local-grafana` (set in
`helm/grafana/values/local.yaml`; use `admin.existingSecret` anywhere real). Explore > Tempo searches traces, Explore > Loki searches logs
(`{service_name="inventory-system"}` for the app, `{namespace="argocd"}` for a namespace's pods).

To send an app's telemetry, point its OpenTelemetry SDK at
`OTEL_EXPORTER_OTLP_ENDPOINT=http://alloy.alloy.svc.cluster.local:4318`. If it sends its
logs that way too, give its pods the annotation `observability.toolkit/logs: otlp` so Alloy
doesn't also collect them from stdout. The Inventory-System chart does both (`telemetry.*`
values).

Storage is small and local, and nothing is highly available: this is for testing, not a
production setup. Images come from Docker Hub and quay.io; a kind cluster on your own machine
stays well inside Docker Hub's anonymous pull limit. To upgrade a component, bump the
dependency `version` in its `Chart.yaml`.

## Add an app

1. Add `helm/<app>/` with a `Chart.yaml`, `values.yaml` and `values/local.yaml`. Copy
   `helm/inventory-system/` for your own chart (with `templates/`), or `helm/grafana/` to wrap an
   upstream chart (no `templates/`: list it under `dependencies` and put its settings under its
   name).
2. List it under `applications` in `helm/argocd-cluster-definitions/clusters/local.yaml`
   (`- name: <app>`; set `namespace` to deploy somewhere other than a namespace named `<app>`).
3. Push to `main`; the root app creates the Application.

## Moving from the earlier layouts

Earlier layouts used a root Application named `root` (observability in one `observability`
namespace) or `toolkit`, or an ApplicationSet named `toolkit`. On a cluster bootstrapped from them, remove the
old root, then apply the new one; it takes over the app Applications, which keep their names:

```sh
kubectl -n argocd delete application root toolkit --ignore-not-found
kubectl -n argocd delete applicationset toolkit --cascade=orphan --ignore-not-found
kubectl delete namespace observability --ignore-not-found
kubectl apply -f deployments/argocd-manifests/argo-manifest.yaml
```
