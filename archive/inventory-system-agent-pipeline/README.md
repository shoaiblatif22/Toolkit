# Inventory-System agent pipeline (archived)

A copy of the agent pipeline setup that Inventory-System used until 2026-12-17, kept for reuse
in the Toolkit. It is not wired to anything here. The reusable workflow and the pipeline
package live in [`.github/workflows/agent-pipeline.yml`](../../.github/workflows/agent-pipeline.yml)
and [`ai/agent_pipeline/`](../../ai/agent_pipeline/).

Files, at the paths they had in Inventory-System:

- `pipeline.yaml`: models, reasoning levels, story labels and the setup, test and lint commands.
- `.github/workflows/agent-pipeline.yml`: a full copy of the workflow instead of a call to the
  reusable one. It adds an owner-only guard (so strangers can't spend the model budget on a
  public repo), a PostgreSQL service for the integration tests, and checkpoint caching.
  It was last updated to install the Flyway CLI and run `app/database/init.sql`.
- `.github/ISSUE_TEMPLATE/`: the story form (it adds the `story` and `agent:triage` labels) and
  a `config.yml` that disables blank issues.

The Inventory-System pieces to fold back into the reusable workflow, if the pipeline returns,
are the owner-only guard and a setup step for services such as PostgreSQL.
