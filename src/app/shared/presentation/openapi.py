from typing import Any

from fastapi import FastAPI

from app.shared.presentation.problems import PROBLEM_MEDIA_TYPE, ProblemDetails, ValidationProblem


def document_problem_responses(application: FastAPI) -> None:
    original = application.openapi
    documented: dict[str, Any] | None = None

    def openapi() -> dict[str, Any]:
        nonlocal documented
        document = original()
        if document is documented:
            return document
        schemas = document.setdefault("components", {}).setdefault("schemas", {})
        for model in (ProblemDetails, ValidationProblem):
            schema = model.model_json_schema(ref_template="#/components/schemas/{model}")
            schemas.update(schema.pop("$defs", {}))
            schemas[model.__name__] = schema

        def response(description: str, model: str) -> dict[str, Any]:
            return {
                "description": description,
                "headers": {"X-Request-ID": {"schema": {"type": "string", "format": "uuid"}}},
                "content": {
                    PROBLEM_MEDIA_TYPE: {"schema": {"$ref": f"#/components/schemas/{model}"}}
                },
            }

        for path_item in document.get("paths", {}).values():
            for method, operation in path_item.items():
                if method not in {
                    "get",
                    "put",
                    "post",
                    "delete",
                    "patch",
                    "head",
                    "options",
                    "trace",
                }:
                    continue
                responses = operation.setdefault("responses", {})
                responses.setdefault("500", response("Unexpected server error", "ProblemDetails"))
                default_schema = (
                    responses.get("422", {})
                    .get("content", {})
                    .get("application/json", {})
                    .get("schema", {})
                    .get("$ref")
                )
                if default_schema == "#/components/schemas/HTTPValidationError":
                    responses["422"] = response("Validation failed", "ValidationProblem")
                    responses.setdefault("400", response("Malformed JSON", "ValidationProblem"))
                for response_spec in responses.values():
                    if "$ref" not in response_spec:
                        response_spec.setdefault("headers", {}).setdefault(
                            "X-Request-ID", {"schema": {"type": "string", "format": "uuid"}}
                        )
        documented = document
        return document

    application.openapi = openapi  # type: ignore[method-assign]
