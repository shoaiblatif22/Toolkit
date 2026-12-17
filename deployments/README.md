# Deployments

A local testing area for deploying apps to Kubernetes with [Argo CD](https://argo-cd.readthedocs.io/),
using the app-of-apps pattern: one root Application watches `apps/`, and each file there
deploys one app's Helm chart from `workloads/`.

```
deployments/
├── bootstrap/               # applied by hand, once per cluster
│   ├── kind-cluster.yaml    # local cluster definition
│   └── root-app.yaml        # Argo CD root Application -> deployments/apps
├── apps/                    # one Argo CD Application per app
│   └── inventory-system.yaml
└── workloads/               # one Helm chart per app
    └── inventory-system/
        ├── Chart.yaml
        ├── values.yaml      # image, replicas, port and non-secret settings
        └── templates/
            ├── deployment.yaml
            ├── service.yaml
            └── configmap.yaml   # non-secret settings from values.yaml
```

## Start a local cluster

Needs Docker, [kind](https://kind.sigs.k8s.io/) and `kubectl`.

```sh
kind create cluster --config deployments/bootstrap/kind-cluster.yaml
kubectl create namespace argocd
kubectl apply -n argocd --server-side -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml
kubectl -n argocd rollout status deploy/argocd-server
kubectl apply -f deployments/bootstrap/root-app.yaml
```

Open the Argo CD UI:

```sh
kubectl -n argocd port-forward svc/argocd-server 8080:443
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d
```

Then browse to <https://localhost:8080> and sign in as `admin`. Argo CD deploys whatever is on
Toolkit's `main` branch, so push a change there to see it sync.

## Inventory-System

The API runs from `ghcr.io/shoaiblatif22/inventory-system:latest`, the image the CI/CD
template pushes after approval. Change the image tag, replicas or settings in
`workloads/inventory-system/values.yaml`. Non-secret settings go under `config:` and reach
the pod through the ConfigMap. Secrets such as the database URLs don't belong in a ConfigMap or
in git, so the chart loads them from a Secret you create by hand (`existingSecret`):

```sh
kubectl create namespace inventory-system
kubectl -n inventory-system create secret generic inventory-system-env \
  --from-literal=CATALOGUE_DATABASE_URL='postgresql+psycopg://inventory_api:local-app@host.docker.internal/catalogue' \
  --from-literal=STOCK_DATABASE_URL='postgresql+psycopg://inventory_api:local-app@host.docker.internal/stock'
kubectl -n inventory-system port-forward svc/inventory-system-api 8000:80   # http://localhost:8000/health
```

Each Inventory-System module has its own database, so the API needs both URLs. The example
URLs point at the Postgres from Inventory-System's `docker compose up`. Check
the host name for your Docker setup; `host.docker.internal` works on Docker Desktop. If the
ghcr.io package is private, also add an image pull secret.

## Add an app

1. Copy `workloads/inventory-system/` to `workloads/<app>/`, then change `Chart.yaml`, the
   templates and `values.yaml`.
2. Copy `apps/inventory-system.yaml` to `apps/<app>.yaml` and change the name, path and
   namespace.
3. Push to `main`; the root app picks it up.
