# Agent pipeline

Turns GitHub **story** issues into pull requests with four agents:

| Agent | Job | Can edit code |
| --- | --- | --- |
| Ticket | Refines rough ideas into stories (Streamlit UI or CLI), files them, checks human-written stories | No |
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

`.github/ISSUE_TEMPLATE/story.yml` (copy it into each target repo) has the required sections:
Story, Requirements, User Interaction / Design / User Flow, Acceptance Criteria, Testing, plus
optional Depends on and Out of scope.

Existing backlogs work too: `##` or `###` headings, and aliases such as "User story",
"Business acceptance criteria", "Technical notes", "Testing required", "Dependencies"
("Blocked by #N") and "Definition of done". Only the story, acceptance criteria and testing
sections are required. Set `story_labels` in `pipeline.yaml` (for example
`["type: story", "type: chore"]`) to match your backlog's labels.

Labels drive the queue (`agent-pipeline labels` creates them):

`agent:triage` → `agent:ready` → `agent:in-progress` → `agent:pr-open` | `agent:needs-info` | `agent:blocked`

The next story is the oldest open `story` + `agent:ready` issue (`priority:high` first) whose
`Depends on` issues are all closed. Only one story is built at a time.

## Setup in a target repo

1. Copy `pipeline.example.yaml` to `pipeline.yaml` and set your test commands and models.
   Reasoning effort defaults to `medium` for every agent; override it per agent under
   `reasoning:` (`minimal` to `max`, or `null` for the model's own default).
2. Copy `.github/ISSUE_TEMPLATE/` from this repo.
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
pip install -e ".[ui,dev]"
agent-pipeline ui                    # Streamlit ticket UI
agent-pipeline ticket "idea" --create
agent-pipeline check 12              # ticket agent checks issue #12
agent-pipeline next                  # build the next ready story
agent-pipeline run 12 [--resume]     # build one story, or resume from its checkpoint
pytest                               # tests use scripted models, no API keys needed
```

### Ticket UI

1. **New ticket**: fill in the story fields (only title and story are required).
2. **Refine**: the ticket agent returns a cleaned-up story, clarifying questions, assumptions
   and possible duplicates. Answer, edit, and refine again as often as you like.
3. **Preview and create**: shows the exact issue; creating it labels it `agent:ready`.
4. **Queue** tab: stories in pickup order and by state.

## Layout

```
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
  ui/app.py        Streamlit ticket UI
  cli.py           agent-pipeline command
```
