"""RFC 9457 translation at the HTTP boundary."""

import logging
from collections.abc import Mapping
from http import HTTPStatus
from typing import Any, Literal, cast
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, Response
from starlette.types import HTTPExceptionHandler

from app.shared.logging import request_id_context

PROBLEM_MEDIA_TYPE = "application/problem+json"
VALIDATION_TYPE = "https://alonsovndev.com/problems/validation-failed"
MALFORMED_JSON_TYPE = "https://alonsovndev.com/problems/malformed-json"
logger = logging.getLogger(__name__)

Location = Literal["body", "query", "path", "header", "cookie"]


class FieldError(BaseModel):
    location: Location
    path: list[str | int]
    code: str
    message: str


class ProblemDetails(BaseModel):
    type: str
    title: str
    status: int
    requestId: str


class ValidationProblem(ProblemDetails):
    errors: list[FieldError]


def request_id(request: Request | None = None) -> str:
    if request is not None:
        value = getattr(request.state, "request_id", None)
        if isinstance(value, str):
            return value
    return request_id_context.get() or str(uuid4())


def status_problem(
    status: int, correlation_id: str, headers: Mapping[str, str] | None = None
) -> JSONResponse:
    try:
        title = HTTPStatus(status).phrase
    except ValueError:
        title = "HTTP error"
    payload = ProblemDetails(
        type="about:blank", title=title, status=status, requestId=correlation_id
    )
    return JSONResponse(
        payload.model_dump(), status_code=status, media_type=PROBLEM_MEDIA_TYPE, headers=headers
    )


async def handle_http_error(request: Request, error: HTTPException) -> Response:
    headers = {
        key: value
        for key, value in (error.headers or {}).items()
        if key.lower() not in {"content-type", "content-length", "x-request-id"}
    }
    # HTTP does not permit a body on these statuses.
    if error.status_code < 200 or error.status_code in {204, 304}:
        return Response(status_code=error.status_code, headers=headers)
    return status_problem(error.status_code, request_id(request), headers)


_VALIDATION_MESSAGES = {
    "missing": ("required", "This field is required."),
    "extra_forbidden": ("unexpectedField", "An unexpected field was supplied."),
    "string_too_short": ("tooShort", "The value is too short."),
    "string_too_long": ("tooLong", "The value is too long."),
    "greater_than": ("outOfRange", "The value is outside the allowed range."),
    "greater_than_equal": ("outOfRange", "The value is outside the allowed range."),
    "less_than": ("outOfRange", "The value is outside the allowed range."),
    "less_than_equal": ("outOfRange", "The value is outside the allowed range."),
}


def _resolve_schema(schema: dict[str, Any], document: dict[str, Any]) -> dict[str, Any]:
    ref = schema.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
        target = document.get("components", {}).get("schemas", {}).get(ref.rsplit("/", 1)[-1])
        if isinstance(target, dict):
            return target
    return schema


def _safe_body_path(
    path: list[Any], schema: dict[str, Any], document: dict[str, Any]
) -> list[str | int]:
    """Only expose declared properties and real array indexes, never dynamic mapping keys."""
    safe: list[str | int] = []
    for part in path:
        schema = _resolve_schema(schema, document)
        properties = schema.get("properties", {})
        if isinstance(part, str) and part in properties:
            safe.append(part)
            schema = properties[part]
        elif type(part) is int and part >= 0 and schema.get("type") == "array":
            safe.append(part)
            schema = schema.get("items", {})
        else:
            break
    return safe


def _safe_path(request: Request, location: Location, path: list[Any]) -> list[str | int]:
    route = request.scope.get("route")
    route_path = getattr(route, "path_format", None)
    if not isinstance(route_path, str):
        return []
    document = request.app.openapi()
    operation = document.get("paths", {}).get(route_path, {}).get(request.method.lower(), {})
    if location == "body":
        schema = operation.get("requestBody", {}).get("content", {}).get("application/json", {})
        return _safe_body_path(path, schema.get("schema", {}), document)
    for parameter in operation.get("parameters", []):
        if parameter.get("in") == location and path and parameter.get("name") == path[0]:
            return [path[0], *_safe_body_path(path[1:], parameter.get("schema", {}), document)]
    return []


async def handle_validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
    errors = error.errors()
    malformed = any(item.get("type") == "json_invalid" for item in errors)
    status = 400 if malformed else 422
    fields: list[FieldError] = []
    if malformed:
        fields.append(
            FieldError(location="body", path=[], code="invalidJson", message="Invalid JSON.")
        )
    else:
        for item in errors:
            raw_location = list(item.get("loc", ()))
            location: Location = "body"
            if raw_location and raw_location[0] in {"body", "query", "path", "header", "cookie"}:
                location = raw_location.pop(0)
            code, message = _VALIDATION_MESSAGES.get(
                item.get("type", ""), ("invalidValue", "The value is invalid.")
            )
            fields.append(
                FieldError(
                    location=location,
                    path=_safe_path(request, location, raw_location),
                    code=code,
                    message=message,
                )
            )
    payload = ValidationProblem(
        type=MALFORMED_JSON_TYPE if malformed else VALIDATION_TYPE,
        title="Malformed JSON" if malformed else "Validation failed",
        status=status,
        requestId=request_id(request),
        errors=fields,
    )
    return JSONResponse(payload.model_dump(), status_code=status, media_type=PROBLEM_MEDIA_TYPE)


def unexpected_problem(error: Exception, correlation_id: str) -> JSONResponse:
    logger.error("api.unhandled_error", exc_info=error)
    return status_problem(500, correlation_id)


def register_problem_handlers(application: FastAPI) -> None:
    application.add_exception_handler(HTTPException, cast(HTTPExceptionHandler, handle_http_error))
    application.add_exception_handler(
        RequestValidationError, cast(HTTPExceptionHandler, handle_validation_error)
    )
