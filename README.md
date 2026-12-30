# Python API template

A minimal Python 3.12+ FastAPI application with Pydantic v2, Clean Architecture, environment YAML configuration, SQLAlchemy async PostgreSQL support, Alembic, and Docker.

The public API contains health endpoints only. A test-only Item example demonstrates DDD entities, application use cases, repository ports, and interchangeable memory/PostgreSQL adapters without adding business tables to the application.

## Local startup

Prerequisites: Python 3.12, GNU Make (macOS, Linux or WSL2), and Docker with Compose v2 for PostgreSQL tests and containers.

```sh
make install
# Optional: copy configuration defaults without overwriting an existing .env
test -f .env || cp .env.example .env
make dev
```

The default local profile uses memory and needs no database. `make install` creates a project-local `.venv`; set `PYTHON` to your Python 3.12 executable if it is not on PATH. Never install into system Python. On native Windows without Make, use `py -3.12 -m venv .venv`, then `.venv\Scripts\python.exe -m pip install -e ".[dev]"` and `.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --no-access-log --reload --port 8080`. WSL2 is recommended for the full Make workflow.

| Endpoint | Success | Failure |
|---|---|---|
| `GET /health` | 200, `{"status":"ok"}` | Process availability only |
| `GET /health/ready` | 200, `{"status":"ready"}` | 503, `{"status":"not_ready"}` |

PostgreSQL readiness runs `SELECT 1` with a two-second timeout. Liveness remains available during database outages. Swagger, ReDoc, and OpenAPI are enabled only in the local and container profiles.

## API errors and request correlation

Application-generated HTTP errors use [RFC 9457 Problem Details](https://github.com/alonsovndev/engineering-handbook/blob/main/docs/adr/adr-009-problem-details-for-error-responses.md) with the media type `application/problem+json` and the handbook's `requestId` extension. For example, a missing route returns:

```json
{
  "type": "about:blank",
  "title": "Not Found",
  "status": 404,
  "requestId": "3f2b8c1e-6d1a-4a53-9f55-0c1d2e3f4a5b"
}
```

| Error | HTTP status | Problem type |
|---|---|---|
| Malformed JSON | 400 | `https://alonsovndev.com/problems/malformed-json` |
| Invalid request fields | 422 | `https://alonsovndev.com/problems/validation-failed` |
| Generic HTTP errors | Original status | `about:blank` |
| Unexpected exception before response starts | 500 | `about:blank` |

Validation problems also include `errors` entries with `location`, `path` (wire field names and array indexes), `code`, and a safe `message`. Unknown/unpublished fields, dynamic mapping keys and union branches that cannot be safely resolved to the declared schema use the nearest known path (or an empty path). Rejected values, arbitrary field names, raw validation messages and exception details are never included. Protocol headers such as `Allow`, `WWW-Authenticate` and `Retry-After` are preserved. The type identifiers are documented here; when building a new service, choose its own controlled problem-type namespace before publishing the API. Clients should branch on type and status, not title or message.

Every HTTP response carries an `X-Request-ID` header. A single canonical UUID supplied by a caller is accepted (normalized to lowercase); missing, malformed or duplicate values are replaced by a generated UUID. It is a correlation identifier, not an authentication credential. The same value appears in problem bodies and application logs. The existing liveness and readiness bodies, including readiness 503, remain unchanged. Proxy-generated errors are outside the application's contract. Once a streaming response has started, its status cannot be replaced; the server remains responsible for reporting the interruption.

Cross-feature HTTP handling lives in `app.shared.presentation`. OpenAPI documents the problem schemas and default framework error responses; when introducing a feature-specific error type, register its mapping at the presentation boundary and document its status and type. Do not raise HTTP exceptions within domain or application logic. The former FastAPI default `detail` error shape is intentionally replaced.

## Logging

Application logs are readable key/value text in local/test profiles and JSON in dev/container/prod. They include timestamp, service, version, environment, level, event and request ID when available. The HTTP boundary emits a request-completion event with method, status and duration, without the raw URL, query, headers or body. Unexpected failures before a response starts emit one error event with exception type and stack frame locations (no raw exception message, source lines or local variables). Use the `app` logger namespace for feature events and follow the handbook's event naming and redaction guidance.

The provided Make and Docker startup commands disable Uvicorn's default raw access log to avoid duplicate request logs and query-string leakage. Use `--no-access-log` for custom Uvicorn startup commands too; proxy, server-level and third-party logging are configured independently. Logging configuration is process-wide for the application namespace, not per application instance. No Sentry or other external exporter is required.

## Configuration

The module in `src/app/config` uses [ProfileConf v0.4.1](https://github.com/alonsovndev/profile-config/releases/tag/v0.4.1) for strict YAML parsing and interpolation, while the application owns typed, immutable Pydantic settings, profile selection, dotenv policy and AWS credential acquisition. The public `load_settings()`, `Settings`, `ConfigurationPaths` and `ConfigurationError` APIs are unchanged. No global configuration singleton is used.

ProfileConf is currently a GitHub pre-release, not a PyPI package. The dependency is pinned to its exact released wheel and SHA-256 in `pyproject.toml`. Initial development installation and Docker builder stages require access to GitHub Releases; the final container installation uses the resolved wheelhouse with networking disabled. Do not replace the direct reference with an unverified bare PyPI package. Before publishing this downstream application as a PyPI package, revisit the direct URL dependency.

| `APP_ENV` | Default backend | PostgreSQL host default |
|---|---|---|
| `local` | memory | localhost |
| `test` | memory | localhost |
| `dev` | postgresql | localhost |
| `container` | postgresql | postgres |
| `prod` | postgresql | Required |

`APP_ENV` defaults to `local`. Profiles are selected at startup from packaged `config_<profile>.yml` files. Restart the process after changing configuration.

An optional `.env` is read from the working directory. Process environment variables take precedence. Production ignores `.env` values, including when `.env` selects the production profile. Loading configuration never changes `os.environ`.

Tagged YAML scalars continue to support `!ENV ${VARIABLE}` and `!ENV ${VARIABLE:default}`, including interpolation within a string. ProfileConf also resolves untagged placeholders in YAML strings; use `$${VARIABLE}` to retain a literal placeholder. Injected values are never reinterpreted. Empty/null YAML documents, missing required variables, malformed or nested placeholders, unknown profiles, and invalid fields fail startup with messages that omit configuration values. For compatibility, base YAML merging, mounted secret files and direct nested environment overrides are disabled; expose each override explicitly in the selected profile YAML.

Set `PERSISTENCE_DRIVER=postgresql` to use PostgreSQL. Supply `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `POSTGRES_DB`. The password has no usable default. Production also requires explicit host, user, and database values. For memory mode, database credentials are not required. Set `APP_NAME` and `LOG_LEVEL` to override application metadata and logging.

Optional settings for managed databases and browsers (defaults keep the previous behavior):

| Variable | Values | Use |
|---|---|---|
| `POSTGRES_SSL_MODE` | `disable` (default), `require` | `require` encrypts the connection for RDS and Supabase without verifying the server certificate (verification is TBD). `disable` sends no SSL setting, so asyncpg's default (`prefer`) still negotiates TLS when the server offers it. |
| `POSTGRES_POOL_MODE` | `queue` (default), `null` | `null` disables SQLAlchemy pooling and asyncpg prepared-statement reuse. Use it behind a transaction-mode pooler (Supabase pooler, PgBouncer) and on AWS Lambda. |
| `POSTGRES_CREDENTIALS_JSON` | `{"username":"...","password":"..."}` | Sets the user and password from one JSON value, the format of an RDS-managed secret. ECS injects it from Secrets Manager. Overrides `POSTGRES_USER` and `POSTGRES_PASSWORD`; available in the `dev`, `container`, and `prod` profiles. |
| `POSTGRES_CREDENTIALS_SECRET_ARN` | Secrets Manager secret ARN | Reads the credentials JSON above from AWS at startup, so no password is stored in the environment. Needs the `aws` extra (`pip install '.[aws]'`) and `secretsmanager:GetSecretValue` on the secret. Ignored when `POSTGRES_CREDENTIALS_JSON` is set. Failures stop startup and report only the error type. The secret is read once at startup, so after a rotation restart the service. Ignored outside the `dev`, `container`, and `prod` profiles or with `PERSISTENCE_DRIVER=memory`. |
| `CORS_ALLOWED_ORIGINS` | Comma-separated origins | Empty disables CORS. Origins must look like `https://host[:port]` with no path or trailing slash; `*` is rejected. The `Authorization`, `Content-Type` and `X-Request-ID` headers are allowed; the response `X-Request-ID` is exposed to allowed origins. Credentials are not allowed. |

Never commit `.env` or print settings with unredacted secrets. `.env.example` contains variable names and no usable credentials.

## Docker

For PostgreSQL, copy `.env.example` to `.env` and set your own `POSTGRES_PASSWORD`:

```sh
docker compose up --build --wait
```

Compose selects the container/PostgreSQL profile, waits for PostgreSQL, runs Alembic once, and then starts the API on port 8080. `APP_PORT` changes the host port. PostgreSQL data uses a named volume, and the database port is not exposed to the host.

For a standalone memory container:

```sh
docker build -t template-api-python:local .
docker run --rm -p 8080:8080 -e APP_ENV=container -e PERSISTENCE_DRIVER=memory template-api-python:local
```

The image runs as non-root UID 999. Configuration YAML is packaged with the application; host `.env`, virtual environments, and test fixtures are excluded from the image. Image tags and dependency bounds are a starter baseline; release builds should lock their resolved dependencies and image digest.

## Deployment targets

| Target | Build | Notes |
|---|---|---|
| Container (ECS, local) | `docker build .` | Default image. Use `/health` for load balancer checks and `/health/ready` for container checks. |
| AWS Lambda | `docker build --target lambda .` | Adds the [AWS Lambda Web Adapter](https://github.com/awslabs/aws-lambda-web-adapter) extension with port 8080 and `/health/ready` as the readiness path. Push to a private ECR repository (the shared `docker-push` workflow accepts `target: lambda`) and deploy by digest. Set `POSTGRES_POOL_MODE=null` and `POSTGRES_CREDENTIALS_SECRET_ARN`. |

Building the `lambda` target pulls the adapter layer from `public.ecr.aws`. The adapter runs only inside Lambda, so a local `docker run` of that image tests the application, not the adapter.

Run migrations as a separate, one-off step with the same image (`alembic upgrade head`), never at startup. Behind a transaction-mode pooler, point migrations at the direct database connection or the session pooler.

## Migrations

Alembic reads the same validated settings as the API. For local CLI use, select PostgreSQL and set connection variables in `.env` or the process environment:

```sh
alembic upgrade head
alembic revision --autogenerate -m "add feature tables"
alembic check
```

The initial baseline establishes Alembic history without creating business tables. Model registration belongs in the shared infrastructure metadata registry. Import each new feature's ORM models there before generating a migration, inspect the generated revision, and run it explicitly before deploying the API. The application never runs migrations or `create_all()` at startup.

Production Alembic configuration never discovers the Item test migrations. The repository's Alembic files are deployment assets; run CLI migrations from the checkout or supplied Docker image, not from a wheel alone.

## Architecture and adding a feature

```text
src/app/
  config/                   # YAML loading and validated settings
  container.py              # Concrete dependency assembly
  main.py                   # Application factory and router registration
  features/<feature>/
    domain/                 # Pure entities, invariants, repository ports
    application/            # Use cases and boundary contracts
    infrastructure/         # ORM models and concrete adapters
    presentation/           # FastAPI routers and Pydantic HTTP schemas
  shared/infrastructure/    # Database URL, engine, and model registry
tests/
  unit/
  integration/
  architecture/
  support/items/            # Test-only entity, use cases, and adapters
  fixtures/alembic/          # Test-only migration extension
```

Only create layers that the feature needs. Health has no domain layer because it has no business invariants.

1. Define domain entities and invariants with standard Python types.
2. Define an intention-revealing repository port and application use cases. Return application result objects across the presentation boundary.
3. Implement infrastructure adapters and map explicitly between ORM records and domain entities.
4. Keep routes thin and define Pydantic request/response schemas in presentation.
5. Assemble concrete dependencies in `container.py`, register the router in `main.py`, and add focused tests.
6. Register ORM metadata and add an inspected Alembic migration if persistence is needed.

Domain and application layers cannot import framework or infrastructure code. Presentation may use the composition root for dependency providers. Health backend selection is independent of the test-only repositories.

The application container owns one engine/session factory per lifespan. Give each operation its own session. Repository writes flush; the application operation or its composition boundary commits or rolls back the transaction before returning a response:

```python
async with session_factory() as session, session.begin():
    result = await CreateItem(PostgreSQLItemRepository(session)).execute(command)
```

The snippet illustrates the test-only example. No generic repository, unit-of-work framework, authentication, or domain event infrastructure is included.

## Verification

Run fast checks without a database:

```sh
make test
make lint
make typecheck
make build
```

Run real PostgreSQL repository and migration tests:

```sh
make test-postgres
```

Run the full local and hosted CI quality gate (requires local Docker with Compose v2):

```sh
make ci
```

This checks Ruff lint/format, strict mypy, the full pytest suite (including disposable PostgreSQL), an overall application line-coverage gate of 80%, and the package build. Coverage is reported to the terminal and `coverage.xml`. `make test` is a faster database-free check and does not enforce the full-suite coverage threshold. Use `make format` to apply formatting and `make docker` to build the default image.

GitHub Actions runs the same `make ci` command for pull requests targeting `main` and pushes to `main`, plus a separate Docker build and Conventional Commits PR-title check. Reusable workflows are pinned to a tested commit from [github-workflows](https://github.com/alonsovndev/github-workflows). No cloud credentials, deployment, or separate PostgreSQL service are required; hosted branch protection should require the successful jobs.

For AI-assisted development see [AGENTS.md](AGENTS.md) and the optional [Code Agent Harness](https://github.com/alonsovndev/code-agent-harness). Engineering standards are documented in the [Engineering Handbook](https://github.com/alonsovndev/engineering-handbook).

The runner defaults to PostgreSQL-marked tests; `--all` selects the full suite for CI. The runner requires a local Docker socket and rejects remote Docker hosts/contexts before starting containers. It creates a uniquely named Compose project, generates an ephemeral password, discovers a loopback-only port, runs the PostgreSQL-marked tests, and removes its containers afterward. The test database uses temporary storage, never the application volume. Test connection settings are derived only from the runner, never from application configuration or an arbitrary DSN. Tests reject non-test environments and database identities.

PostgreSQL tests cover repository parity, commit/rollback, readiness, and migration upgrade/downgrade/re-upgrade/schema drift. An unfiltered `pytest` requires the PostgreSQL runner environment; use the commands above for the two suites.

Architecture tests enforce inward imports for production features and the test-only example. The application wheel includes config YAML and excludes test packages. The package build uses a disposable PEP 517 environment with compatible setuptools, leaving shared tooling unchanged. If using `--no-isolation`, the active environment requires setuptools 68 or newer for Python 3.12 compatibility.
