# CI/CD templates

A reusable GitHub Actions pipeline that any repo can call. It runs these jobs:

| Job | What it does | Runs on |
| --- | --- | --- |
| `build` | Installs the project, runs `lint-command`, then `build-command` | every push and PR |
| `unit-tests` | Runs `unit-test-command`, with no services | after `build` |
| `integration-tests` | Optionally starts PostgreSQL and RabbitMQ, then runs `integration-test-command` | after `build`, alongside `unit-tests`; skipped when the command is empty |
| `docker` | Builds the image from `dockerfile` and pushes it as `:<sha>`, plus `:latest` on `latest-branch` | after both test jobs pass |

Every run pushes its image, pull requests included, so each PR has an image to try. Pull
requests from forks get a read-only token, so their image is built but not pushed. There
is no approval step.

GitHub only runs reusable workflows from `.github/workflows/`, so the template itself is
[`.github/workflows/ci-cd.yml`](../.github/workflows/ci-cd.yml). This folder holds its docs
and an example caller.

## Use it in a repo

1. Copy [`examples/ci-cd.yml`](examples/ci-cd.yml) to `.github/workflows/ci-cd.yml`.
2. Under `with:`, set only the values that differ from the defaults below. Anything you
   pass overrides the Toolkit default; anything you leave out keeps it.
3. The caller must grant `packages: write` so the job's `GITHUB_TOKEN` can push to ghcr.io.

Pin `@main` to a tag or commit SHA if you want template changes to reach the repo only
when you choose.

## Inputs

| Input | Default | Notes |
| --- | --- | --- |
| `python-version` | `3.13` | |
| `install-command` | `pip install -e ".[dev]"` | Runs in build and both test jobs |
| `lint-command` | `ruff check .` | Empty skips it |
| `build-command` | `python -m pip wheel --no-deps --wheel-dir dist .` | Empty skips it |
| `unit-test-command` | `pytest -q` | Several lines run in order and stop at the first failure |
| `integration-test-command` | empty | Same, in the job with the services. Empty skips the job |
| `test-env` | empty | Extra integration-test environment, one `KEY=VALUE` per line |
| `postgres-image` | empty | e.g. `postgres:18`; starts it on `localhost:5432` |
| `postgres-db` | `app` | |
| `postgres-password` | `postgres` | Throwaway test database only |
| `rabbitmq-image` | empty | e.g. `rabbitmq:4`; starts container `rabbitmq` on `localhost:5672` |
| `rabbitmq-user` / `rabbitmq-password` | `app` / `app` | Throwaway broker only |
| `docker-context` | `.` | |
| `dockerfile` | `Dockerfile` | |
| `registry` | `ghcr.io` | |
| `image-name` | `<owner>/<repo>` | Lower-cased automatically |
| `latest-branch` | `main` | Runs on this branch also push `:latest` |

Secrets `registry-username` and `registry-password` are only needed for a registry other
than ghcr.io; for ghcr.io the job's own `GITHUB_TOKEN` is used.
