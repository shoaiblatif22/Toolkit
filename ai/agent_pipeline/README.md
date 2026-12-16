# Agent pipeline

Turns GitHub **story** issues into pull requests with four agents:

| Agent | Job | Can edit code |
| --- | --- | --- |
| Ticket | Checks human-written story issues; can also refine a rough idea into a story from the CLI | No |
| Coding | Implements the story and its unit tests | Yes |
| Integration test | Merges latest main, wires the feature in, adds integration tests | Yes |
| Validation | Checks every acceptance criterion against the code and real test output | No (read-only) |

[LangGraph](https://github.com/langchain-ai/langgraph) orchestrates; each agent is a
[Pydantic AI](https://github.com/pydantic/pydantic-ai) agent with a typed output.

```
fetch_issue → setup_branch → coding → run_unit_tests ─fail─► coding (max limits.unit)
                                          │ pass
                                     integration → run_integration_tests ─fail─► integration
                                          │ pass
                                      validation ─not met─► coding (max limits.validation)
                                          │ pass
                                       open_pr → END        any limit hit → escalate (agent:blocked)
```

Test results are produced by graph nodes running your configured commands, never by an
agent's own claims. The validator's verdict is checked in code: every acceptance criterion
must be `met` and both test runs must pass.

**The pipeline never merges.** It opens a PR only when everything passes. Protect your base
branch (require one approving review and passing checks, no bypass for the agent's token) so
GitHub enforces human review.

## Story issues

Stories are written as GitHub issues. `templates/ISSUE_TEMPLATE/` holds a repository-agnostic
issue form: copy the folder to `.github/ISSUE_TEMPLATE/` in any target repo and "Story" appears
under New issue. It asks for Story, Requirements, User Interaction / Design / User Flow,
Acceptance Criteria and Testing, plus optional Depends on, Out of scope and Definition of done.
Keep the field labels unchanged, because the pipeline finds each section by its heading.

Existing backlogs work too: `##` or `###` headings, and aliases such as "User story",
"Business acceptance criteria", "Technical notes", "Testing required", "Dependencies"
("Blocked by #N") and "Definition of done". Only the story, acceptance criteria and testing
sections are required. Set `story_labels` in `pipeline.yaml` (for example
`["type: story", "type: chore"]`) to match your backlog's labels.

Labels drive the queue (`agent-pipeline labels` creates them):

`agent:triage` → `agent:ready` → `agent:in-progress` → `agent:pr-open` | `agent:needs-info` | `agent:blocked`

The next story is the oldest open `story` + `agent:ready` issue (`priority:high` first) whose
`Depends on` issues are all closed. Only one story is built at a time.

## Coding standards

Every coding, integration and validation run gets general clean-code rules (in
`prompts/coding.md` and `prompts/integration.md`). On top of those, a language guide from
`prompts/languages/` is added for the repo's language. `python.md` sets the project layout (`__main__.py` entry point, `controller.py` endpoints with no business logic, `service.py` business logic, `repository.py` database access, `config.py` settings) requires Pydantic for all data validation (request and response models, domain models, message payloads, settings), and covers typing and idioms,
OOP and SOLID, when to use common design patterns (repository, service layer, strategy,
adapter, dependency injection), error handling and pytest conventions. The language is
detected from marker files such as `pyproject.toml`, or set with `language:` in
`pipeline.yaml`. To add a language, add `prompts/languages/<name>.md` and its marker files in
`prompts/__init__.py`. The validator reports code-quality problems as non-blocking notes on
the PR.

## Resuming after a failure

LangGraph saves a checkpoint after every stage, and the agent branch is pushed after every
coding and integration step. In Actions the checkpoint database is kept between runs with
the cache (saved even when a run fails or is cancelled). So a retry doesn't pay for work
that's already done:

- If a run crashed or was cancelled, relabel the issue `agent:ready` and the next run
  continues with the stage that was running.
- If a story is blocked, fix the story or the code on the agent branch and relabel it
  `agent:ready`. The pipeline re-reads the story, resets the retry counters and continues
  from the stage that failed.
- A cancelled run marks its issue `agent:blocked`, so the queue isn't stuck.
- `agent-pipeline run N --fresh` ignores the checkpoint and starts again.

If you write your own workflow instead of calling the reusable one, set `cache-mode: write` on
the build job: runs started by issue events otherwise get read-only cache access and the
checkpoint is never saved.

## Setup in a target repo

1. Copy `pipeline.example.yaml` to `pipeline.yaml` and set your test commands and models.
   Reasoning effort defaults to `medium` for the coding agent and `low` for the others;
   override it per agent under `reasoning:` (`minimal` to `max`, or `null` for the model's
   own default). Prompt caching is always on, with an OpenAI cache key per repo and agent,
   so the growing conversation in each agent's tool loop is billed at the cached rate.
2. Copy `templates/ISSUE_TEMPLATE/` to `.github/ISSUE_TEMPLATE/`.
3. Copy `examples/agent-pipeline-caller.yml` to `.github/workflows/`.
4. Add secrets: `TOOLKIT_TOKEN` (read access to Toolkit), the API keys for the providers you
   use (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `SELFHOSTED_LLM_KEY`), and
   ideally `AGENT_GITHUB_TOKEN` (a GitHub App or fine-grained token with contents, issues and
   pull requests write). PRs and labels made with the default `GITHUB_TOKEN` do not trigger
   other workflows, so without it your CI will not run on the agent's PRs and newly-ready
   stories wait for the next scheduled run.
5. In Toolkit's Settings > Actions > General > Access, allow repositories owned by you to use
   its workflows (needed because Toolkit is private).
6. Run `agent-pipeline labels` once, and turn on branch protection for `main`.

A self-hosted model must be reachable from the Actions runner: expose it behind auth or use a
self-hosted runner next to it.

## Local use

```bash
pip install -e ".[dev]"
agent-pipeline ticket "idea" --create
agent-pipeline check 12              # ticket agent checks issue #12
agent-pipeline next                  # build the next ready story
agent-pipeline run 12 [--fresh]      # build one story (resumes from its checkpoint unless --fresh)
pytest                               # tests use scripted models, no API keys needed
```

## Layout

```
templates/         issue form to copy into target repos
src/agent_pipeline/
  config.py        pipeline.yaml schema
  llm.py           any-provider model factory
  models.py        Story, RefinedStory, CodeChange, TestReport, ValidationReport ...
  story_format.py  issue markdown <-> Story
  graph.py         LangGraph state, nodes and routing
  runner.py        run one issue / the next issue, with SQLite checkpoints
  tools.py         sandboxed file and test tools for agents
  workspace.py     git checkout, commands, push
  agents/          ticket.py, code_agents.py
  prompts/         one instructions file per agent
  github/          REST client, labels, ordered queue
  cli.py           agent-pipeline command
```
