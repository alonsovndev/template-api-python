# Agent instructions

This is a minimal, reusable FastAPI starter, not a business application.

## Standards and workflow

- Follow the [Engineering Handbook](https://github.com/alonsovndev/engineering-handbook): feature-first Clean Architecture, Python 3.12, Pydantic v2, explicit dependency injection, and conventional commit/PR titles.
- Use [Code Agent Harness](https://github.com/alonsovndev/code-agent-harness) if installed: start-work for implementation, audit-backend for read-only review, improve-backend for scoped improvements. Use the equivalent syntax in your assistant. The harness is optional; these repository rules apply independently.
- Keep changes proportional to the task. Do not introduce a generic repository, additional layers, frameworks, authentication, cloud infrastructure, or shared libraries without a concrete requirement and approval.
- Preserve public API contracts unless a change is explicitly requested. Keep business examples in tests, not production routes/tables.
- Keep domain/application independent of frameworks and infrastructure. Wire concrete adapters in the composition root and test dependency direction.
- Use a project-local virtual environment; never install dependencies into system Python.

## Verification

- `make install` installs development dependencies in `.venv`.
- `make test` runs the database-free suite; `make test-postgres` runs isolated integration tests.
- `make lint`, `make typecheck`, and `make ci` are the quality gates. Before completing changes, run the applicable checks; prefer full `make ci` (requires local Docker), and report any checks that could not run.
- Keep overall application line coverage at least 80%; add meaningful regression tests, never weaken the gate or bypass the disposable database runner.
- Do not run migrations or tests against a real application database. Never commit secrets or enable deployment by default.
- Do not push, open PRs, merge, publish, or provision infrastructure without explicit authorization. Prefer squash merging reviewed PRs.
