## Python guidelines

This repository is Python. Follow its existing conventions first; where it has none, use
these.

Project layout (required):
Each package or feature module is split into these files, and each file keeps to its role:
- `__main__.py`: the entry point (`python -m <package>`). It only loads config, wires the
  objects together (repository into service, service into controller) and starts the app.
  No business logic.
- `controller.py`: the API endpoints (routes, request and response models). A controller
  parses and validates the request, calls one service method, and maps the result or the
  service's exceptions to a response. No business logic and no database access.
- `service.py`: the business logic. Services enforce the rules and orchestrate the use
  case. They depend on repository interfaces passed in through the constructor and never
  import the web framework, HTTP types or SQL.
- `repository.py` (or a `repository/` package when there are several): all database access.
  Repositories take and return domain objects, hide queries and ORM details, and hold no
  business rules.
- `config.py`: settings, read from the environment once with a `pydantic-settings`
  `BaseSettings` class into a typed object that is passed in, not read from globals.
Dependencies point one way only: controller -> service -> repository, and all of them may
use config and the domain models. Never call a repository from a controller or a controller
from a service. Put new code in the file that matches its role, creating the file if the
module doesn't have it yet. Test services with fake repositories, and controllers with a
fake service.

Style and idioms:
- PEP 8 naming: `snake_case` functions and variables, `PascalCase` classes,
  `UPPER_CASE` constants, a leading underscore for module-private names.
- Type-hint every function signature and public attribute with modern syntax
  (`list[str]`, `X | None`). Prefer precise types over `Any`; use `Protocol` for
  structural interfaces and `TypedDict` or a model for structured dicts.
- Use comprehensions, `enumerate`, `zip`, unpacking and `any`/`all` instead of index
  loops. Use `pathlib` for paths and f-strings for formatting.
- Manage resources with `with` (files, locks, connections, transactions).
- Never use a mutable default argument; default to `None` or use
  `dataclasses.field(default_factory=...)`.
- Use `logging` with a module-level `logger = logging.getLogger(__name__)`, never
  `print`, in application code.
- Import at module top, absolute imports, no wildcard imports, no import-time side effects.

Object-oriented design:
- Model domain concepts as small classes with behaviour, not dicts passed around. Use
  Pydantic models for anything that is validated (see below); a plain
  `@dataclass(frozen=True, slots=True)` is fine for internal values that need no validation.
- Keep invariants inside the class: validate in the constructor or `__post_init__`, and
  expose methods that keep the object valid instead of letting callers mutate fields.
- Prefer composition over inheritance. Inherit only for a true "is-a" relationship; keep
  hierarchies shallow. Define seams with `typing.Protocol` (or `abc.ABC` when shared
  behaviour is needed) and inject the implementation through the constructor.
- Follow SOLID: single responsibility per class, open to extension through new
  implementations rather than `if type == ...` chains, substitutable subclasses, narrow
  interfaces, and dependencies on abstractions.
- Use `@property` for computed attributes, `@classmethod` for alternative constructors,
  and `@staticmethod` sparingly (a module function is often clearer).
- Use `enum.Enum` (or `StrEnum`) for fixed sets of values instead of bare strings.

Validation with Pydantic (required):
- Use Pydantic (v2) for all data validation. Don't hand-write `if not isinstance(...)` or
  manual dict checks, and don't add another validation library.
- Request and response bodies are Pydantic `BaseModel`s declared in the controller (or a
  `schemas.py` next to it). Return response models, never raw dicts or ORM rows.
- Express rules declaratively: types, `Field(min_length=..., gt=..., pattern=...)`,
  `Annotated` constraints, `Literal`/`Enum` for fixed values, `@field_validator` for one
  field and `@model_validator` for rules across fields.
- Domain models that must always be valid are Pydantic models too, usually with
  `model_config = ConfigDict(frozen=True, extra="forbid")`. Use `extra="forbid"` on
  input models so unknown fields are rejected.
- Validate at every boundary: HTTP input, message payloads read by the worker, rows mapped
  from the database (`Model.model_validate(row, from_attributes=True)` or `TypeAdapter`),
  third-party API responses, and settings via `pydantic-settings`.
- Turn `ValidationError` into the framework's error response at the edge (FastAPI does this
  for request models); services raise their own domain errors, not `ValidationError`.
- Serialise with `model_dump()` / `model_dump_json()`, not `dict()` or `json.dumps` on models.
- Test validation rules directly: valid input passes, each invalid case raises
  `ValidationError`, using `pytest.mark.parametrize`.

Design patterns, when the problem calls for them (don't add a pattern for its own sake):
- Repository: hide persistence behind an interface the domain depends on.
- Service layer: one place for a use case's orchestration, called by routes, CLIs and
  consumers alike.
- Strategy: interchangeable algorithms behind one Protocol, chosen by configuration.
- Factory or classmethod constructors: build objects with non-trivial setup.
- Adapter: wrap third-party clients so the rest of the code depends on your interface.
- Dependency injection: pass collaborators in (constructor or the framework's DI, such as
  FastAPI `Depends`); don't instantiate them deep inside business code.
- Unit of work / transaction boundary: commit or roll back in one place, not in every
  repository method.

Errors:
- Define specific exception classes per module (subclassing a module base error) and raise
  them with a useful message. Translate them to HTTP or CLI errors at the edge.
- Catch the narrowest exception you can handle. Never use bare `except:` or
  `except Exception: pass`. Re-raise with `raise ... from err` to keep the cause.

Testing with pytest:
- Plain `assert`, one behaviour per test, names like
  `test_<unit>_<condition>_<expected_result>`.
- Arrange, act, assert, with a blank line between each.
- Use fixtures for setup and `@pytest.mark.parametrize` for input variations instead of
  loops or copy-pasted tests.
- Unit tests never touch the network, real databases or the real clock: inject fakes
  through the seams above. Prefer a small fake class over deep `unittest.mock` chains, and
  `monkeypatch` over global patching.
- Use `pytest.raises(SomeError, match=...)` for error paths.
