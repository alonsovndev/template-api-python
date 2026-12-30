import asyncio
import json
import logging
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field

from app.config import Settings
from app.config.models import CorsSettings
from app.main import create_app
from app.shared.logging import request_id_context
from app.shared.presentation.problems import MALFORMED_JSON_TYPE, VALIDATION_TYPE

ORIGIN = "https://client.example.test"
SECRET = "private-value-not-for-logs"


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: int = Field(gt=0)


class Payload(BaseModel):
    items: list[Item]
    metadata: dict[str, int] = Field(default_factory=dict)


def example_application(environment: str = "test") -> FastAPI:
    # Routes are test-only; the starter still exposes health endpoints only.
    settings = Settings(
        environment="prod" if environment == "prod" else "test",
        cors=CorsSettings(allowed_origins=(ORIGIN,)),
    )
    application = create_app(settings)

    @application.post("/example")
    async def example(payload: Payload, count: int = 1) -> dict[str, int]:
        return {"count": count, "items": len(payload.items)}

    @application.get("/blocked")
    async def blocked() -> None:
        raise HTTPException(
            401, detail=SECRET, headers={"WWW-Authenticate": "Bearer", "Retry-After": "2"}
        )

    @application.get("/broken")
    async def broken() -> None:
        raise RuntimeError(SECRET)

    @application.get("/correlation")
    async def correlation(request: Request) -> dict[str, str | None]:
        before = request_id_context.get()
        await asyncio.sleep(0.01)
        return {
            "before": before,
            "after": request_id_context.get(),
            "state": request.state.request_id,
        }

    return application


def assert_problem(
    response: httpx.Response, status: int, problem_type: str = "about:blank"
) -> None:
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["status"] == status
    assert body["type"] == problem_type
    assert body["requestId"] == response.headers["x-request-id"]
    assert str(UUID(body["requestId"])) == body["requestId"]
    assert SECRET not in response.text
    assert "instance" not in body and "detail" not in body


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [("GET", "/missing", 404), ("PUT", "/health", 405), ("GET", "/blocked", 401)],
)
def test_generic_errors_preserve_status_and_protocol_headers(
    method: str, path: str, status: int
) -> None:
    with TestClient(example_application()) as client:
        result = client.request(method, path)
    assert_problem(result, status)
    if status == 405:
        assert "GET" in result.headers["allow"]
    elif status == 401:
        assert result.headers["www-authenticate"] == "Bearer"
        assert result.headers["retry-after"] == "2"


def test_malformed_json_and_safe_validation_paths() -> None:
    with TestClient(example_application()) as client:
        malformed = client.post(
            "/example",
            content=f'{{"items": "{SECRET}',
            headers={"Content-Type": "application/json"},
        )
        invalid = client.post(
            "/example?count=invalid",
            json={"items": [{"amount": 0, SECRET: SECRET}], "metadata": {SECRET: SECRET}},
        )
    assert_problem(malformed, 400, MALFORMED_JSON_TYPE)
    assert malformed.json()["errors"] == [
        {"location": "body", "path": [], "code": "invalidJson", "message": "Invalid JSON."}
    ]
    assert_problem(invalid, 422, VALIDATION_TYPE)
    fields = invalid.json()["errors"]
    assert any(field["path"] == ["items", 0, "amount"] for field in fields)
    assert any(field["location"] == "query" and field["path"] == ["count"] for field in fields)
    assert any(field["code"] == "unexpectedField" for field in fields)
    assert "input" not in invalid.text and "ctx" not in invalid.text


@pytest.mark.parametrize(
    "header", [None, "bad-id", "a" * 1000, "00000000-0000-0000-0000-000000000000"]
)
def test_request_id_is_generated_or_preserved(header: str | None) -> None:
    with TestClient(example_application()) as client:
        response = client.get("/health", headers={"X-Request-ID": header} if header else {})
    generated = response.headers["x-request-id"]
    assert str(UUID(generated)) == generated
    if header and len(header) == 36:
        assert generated == header
    else:
        assert generated != header
    assert response.json() == {"status": "ok"}


def test_duplicate_id_replaced_and_cors_exposes_id() -> None:
    given = str(uuid4())
    with TestClient(example_application()) as client:
        response = client.get(
            "/health",
            headers=[("X-Request-ID", given), ("X-Request-ID", given), ("Origin", ORIGIN)],
        )
        denied = client.options(
            "/health",
            headers={
                "Origin": "https://denied.example.test",
                "Access-Control-Request-Method": "GET",
            },
        )
        allowed = client.options(
            "/health",
            headers={
                "Origin": ORIGIN,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "X-Request-ID",
            },
        )
    assert response.headers["x-request-id"] != given
    assert "X-Request-ID" in response.headers["access-control-expose-headers"]
    assert_problem(denied, 400)
    assert "access-control-allow-origin" not in denied.headers
    assert allowed.status_code == 200 and "x-request-id" in allowed.headers


def test_unexpected_error_is_safe_correlated_and_logged_once(
    capsys: pytest.CaptureFixture[str],
) -> None:
    given = str(uuid4())
    with TestClient(example_application("prod")) as client:
        response = client.get(
            f"/broken?secret={SECRET}",
            headers={"Origin": ORIGIN, "X-Request-ID": given, "Authorization": "Bearer " + SECRET},
        )
    assert_problem(response, 500)
    assert response.headers["x-request-id"] == given
    assert response.headers["access-control-allow-origin"] == ORIGIN
    stderr = capsys.readouterr().err
    assert SECRET not in stderr
    events = [json.loads(line) for line in stderr.splitlines() if line.startswith("{")]
    failures = [event for event in events if event["event"] == "api.unhandled_error"]
    assert len(failures) == 1
    assert failures[0]["requestId"] == given
    assert failures[0]["exception_type"] == "RuntimeError"
    assert failures[0]["stack_trace"]
    completions = [event for event in events if event["event"] == "api.request.completed"]
    assert len(completions) == 1
    assert completions[0]["status"] == 500 and completions[0]["requestId"] == given


async def test_concurrent_request_ids_do_not_leak() -> None:
    application = example_application()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application), base_url="http://test"
    ) as client:
        ids = [str(uuid4()), str(uuid4())]
        results = await asyncio.gather(
            *[client.get("/correlation", headers={"X-Request-ID": value}) for value in ids]
        )
    for result, value in zip(results, ids, strict=True):
        assert result.json() == {"before": value, "after": value, "state": value}
        assert result.headers["x-request-id"] == value
    assert request_id_context.get() is None


def test_openapi_documents_error_media_type_and_health_exception() -> None:
    document = example_application().openapi()
    responses = document["paths"]["/example"]["post"]["responses"]
    for status in ("400", "422", "500"):
        assert "application/problem+json" in responses[status]["content"]
    health = document["paths"]["/health/ready"]["get"]["responses"]
    assert "application/json" in health["503"]["content"]
    assert "X-Request-ID" in health["200"]["headers"]
    assert document["components"]["schemas"]["ValidationProblem"]["properties"]["errors"]


def test_configured_logger_is_not_duplicated() -> None:
    with TestClient(example_application()), TestClient(example_application()):
        handlers = [
            h for h in logging.getLogger("app").handlers if h.name == "template-api-application"
        ]
        assert len(handlers) == 1
