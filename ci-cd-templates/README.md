# CI/CD templates

A reusable GitHub Actions pipeline that any repo can call. It runs four stages:

| Stage | What it does | Runs on |
| --- | --- | --- |
| `build` | Installs the project, runs `lint-command`, then `build-command` | every push and PR |
| `test` | Optionally starts PostgreSQL and RabbitMQ, then runs `test-command` | every push and PR |
| `docker-build` | Builds the image from `dockerfile` and keeps it as an artifact | every push and PR |
| `docker-push` | Pushes that same image as `:<sha>` and `:latest`, **after a manual approval** | pushes to `push-branch` only |

GitHub only runs reusable workflows from `.github/workflows/`, so the template itself is
[`.github/workflows/ci-cd.yml`](../.github/workflows/ci-cd.yml). This folder holds its docs
and an example caller.

## Use it in a repo

1. Copy [`examples/ci-cd.yml`](examples/ci-cd.yml) to `.github/workflows/ci-cd.yml`.
2. Under `with:`, set only the values that differ from the defaults below. Anything you
   pass overrides the Toolkit default; anything you leave out keeps it.
3. Turn on the manual push: in the repo go to **Settings → Environments → New environment**,
   name it `registry` (or your `push-environment`), tick **Required reviewers** and add
   yourself. Each push to `main` then stops before `docker-push` until someone clicks
   **Review deployments → Approve and deploy** on the run. Without required reviewers the
   push runs straight away.

Pin `@main` to a tag or commit SHA if you want template changes to reach the repo only
when you choose.

## Inputs

| Input | Default | Notes |
| --- | --- | --- |
| `python-version` | `3.13` | |
| `install-command` | `pip install -e ".[dev]"` | Runs in build and test |
| `lint-command` | `ruff check .` | Empty skips it |
| `build-command` | `python -m pip wheel --no-deps --wheel-dir dist .` | Empty skips it |
| `test-command` | `pytest -q` | Several lines run in order and stop at the first failure |
| `test-env` | empty | Extra test environment, one `KEY=VALUE` per line |
| `postgres-image` | empty | e.g. `postgres:18`; starts it on `localhost:5432` |
| `postgres-db` | `app` | |
| `postgres-password` | `postgres` | Throwaway test database only |
| `rabbitmq-image` | empty | e.g. `rabbitmq:4`; starts container `rabbitmq` on `localhost:5672` |
| `rabbitmq-user` / `rabbitmq-password` | `app` / `app` | Throwaway broker only |
| `docker-context` | `.` | |
| `dockerfile` | `Dockerfile` | |
| `registry` | `ghcr.io` | |
| `image-name` | `<owner>/<repo>` | Lower-cased automatically |
| `push-branch` | `main` | |
| `push-environment` | `registry` | The environment with required reviewers |

Secrets `registry-username` and `registry-password` are only needed for a registry other
than ghcr.io; for ghcr.io the job's own `GITHUB_TOKEN` is used, so the caller must grant
`packages: write`.
