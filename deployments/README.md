# Deployments

A local testing area for deploying apps to Kubernetes with [Argo CD](https://argo-cd.readthedocs.io/),
using the app-of-apps pattern: one root Application syncs every child Application in
`argocd-manifests/applications/`, and each child deploys one folder of `helm/`.

```
deployments/
├── kind-cluster.yaml            # local cluster definition
├── argocd-manifests/            # everything Argo CD reads
│   ├── argo-manifest.yaml       # root app of apps, applied by hand once per cluster
│   └── applications/            # one child Application per app (and environment)
│       ├── inventory-system.yaml
│       └── prometheus.yaml, grafana.yaml, loki.yaml, tempo.yaml, alloy.yaml
└── helm/                        # one folder per app: its chart or upstream chart values
    ├── inventory-system/        # our Helm chart
    │   ├── Chart.yaml
    │   ├── values.yaml              # defaults every environment shares
    │   ├── values-local.yaml        # kind: bundled Postgres, development mode
    │   ├── values-production.yaml   # example real environment
    │   └── templates/
    │       ├── deployment.yaml   # API, with Flyway migrations as init containers
    │       ├── service.yaml
    │       ├── configmap.yaml    # non-secret settings from values
    │       ├── ingress.yaml      # off unless ingress.enabled
    │       └── postgres.yaml     # local-only Postgres, off unless postgres.enabled
    └── alloy/, grafana/, loki/, prometheus/, tempo/
        └── values.yaml          # our values for the upstream chart
```

```
root (argocd-manifests/argo-manifest.yaml)
 └── argocd-manifests/applications/*.yaml
      ├── inventory-system -> helm/inventory-system (Helm chart in this repo)
      └── alloy, grafana, loki, prometheus, tempo -> upstream chart + helm/<app>/values.yaml
```

## Start a local cluster

Needs Docker, [kind](https://kind.sigs.k8s.io/) and `kubectl`.

```sh
kind create cluster --config deployments/kind-cluster.yaml
kubectl create namespace argocd
kubectl apply -n argocd --server-side -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml
kubectl -n argocd rollout status deploy/argocd-server
kubectl apply -f deployments/argocd-manifests/argo-manifest.yaml
```

Open the Argo CD UI:

```sh
kubectl -n argocd port-forward svc/argocd-server 8080:443
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d
```

Then browse to <https://localhost:8080> and sign in as `admin`. Argo CD deploys whatever is on
Toolkit's `main` branch, so push a change there to see it sync.

## Inventory-System

The Argo CD app renders the chart with `values.yaml` and then `values-local.yaml`. Locally that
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
kubectl -n inventory-system get pods                                        # wait for 1/1
kubectl -n inventory-system port-forward svc/inventory-system-api 8000:80   # http://localhost:8000
```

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

For a real environment, create the Secret by hand (it never goes in git), then add a values
file and an Argo CD Application for it:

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
its last block; create the `inventory_api` login with your own password). Then copy
`argocd-manifests/applications/inventory-system.yaml` to
`argocd-manifests/applications/inventory-production.yaml`, change `metadata.name` and
`destination.namespace`, and set `valueFiles` to `values.yaml` and `values-production.yaml`
(edit that file's tag, host and TLS secret first). Check what a values file renders with:

```sh
helm template inventory-system deployments/helm/inventory-system \
  -f deployments/helm/inventory-system/values-production.yaml
```

## Observability

Logs, traces and metrics for everything in the cluster, in the `observability` namespace. Each
component is an Argo CD Application that installs the upstream Helm chart with Toolkit's
`helm/<component>/values.yaml`, sized for one kind node.

```
app (OpenTelemetry SDK) --OTLP--> Alloy --traces--> Tempo   --+
                                        --logs----> Loki    --+--> Grafana
                                        --metrics-> Prometheus+
every other pod's stdout ---------> Alloy --logs--> Loki
```

| Component | Chart | What it does |
| --- | --- | --- |
| Alloy | `grafana/alloy` | The one collector. Receives OTLP on `alloy.observability:4317` (gRPC) and `:4318` (HTTP), and tails the stdout of every pod. |
| Tempo | `grafana-community/tempo` | Stores traces (24 hours, local disk). |
| Loki | `grafana-community/loki` | Stores logs (3 days, single binary on local disk). OTLP attributes such as `trace_id` are kept as structured metadata. |
| Prometheus | `prometheus-community/prometheus` | Scrapes the cluster and receives the apps' OTLP metrics that Alloy remote-writes (3 days). |
| Grafana | `grafana-community/grafana` | Prometheus, Loki and Tempo set up as data sources and linked: a trace opens its logs, a log line opens its trace. Ships an Inventory-System dashboard in the Toolkit folder. |

Open Grafana:

```sh
kubectl -n observability port-forward svc/grafana 3000:80   # http://localhost:3000
```

Sign in as `admin` with the public local password `local-grafana` (set in
`helm/grafana/values.yaml`; use `admin.existingSecret` anywhere real). Explore > Tempo searches traces, Explore > Loki searches logs
(`{service_name="inventory-system"}` for the app, `{namespace="argocd"}` for a namespace's pods).

To send an app's telemetry, point its OpenTelemetry SDK at
`OTEL_EXPORTER_OTLP_ENDPOINT=http://alloy.observability.svc.cluster.local:4318`. If it sends its
logs that way too, give its pods the annotation `observability.toolkit/logs: otlp` so Alloy
doesn't also collect them from stdout. The Inventory-System chart does both (`telemetry.*`
values).

Storage is small and local, and nothing is highly available: this is for testing, not a
production setup. Images come from Docker Hub and quay.io; a kind cluster on your own machine
stays well inside Docker Hub's anonymous pull limit. To upgrade a component, bump
`targetRevision` in its `argocd-manifests/applications/` file.

## Add an app

1. Add `helm/<app>/`: copy `helm/inventory-system/` for your own chart, or add just a
   `values.yaml` for an upstream chart (like `helm/grafana/`).
2. Copy `argocd-manifests/applications/inventory-system.yaml` (own chart) or `grafana.yaml`
   (upstream chart) to `argocd-manifests/applications/<app>.yaml` and change the name, path or
   chart, and namespace.
3. Push to `main`; the root app picks it up.

## Moving from the old layout

Before this layout the root app watched `deployments/apps/`. A cluster bootstrapped from the old
`bootstrap/root-app.yaml` would find no Applications there and prune its children, so re-apply
the root right after pulling this change:

```sh
kubectl apply -f deployments/argocd-manifests/argo-manifest.yaml
```
