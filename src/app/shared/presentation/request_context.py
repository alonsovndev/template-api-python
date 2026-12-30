import logging
from time import perf_counter
from uuid import UUID, uuid4

from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.shared.logging import request_id_context
from app.shared.presentation.problems import request_id, status_problem, unexpected_problem

REQUEST_ID_HEADER = "X-Request-ID"
logger = logging.getLogger(__name__)


def _correlation_id(scope: Scope) -> str:
    values = Headers(scope=scope).getlist(REQUEST_ID_HEADER)
    if len(values) == 1:
        value = values[0]
        try:
            parsed = UUID(value)
            if str(parsed) == value.lower():
                return str(parsed)
        except ValueError:
            pass
    return str(uuid4())


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        correlation_id = _correlation_id(scope)
        scope.setdefault("state", {})["request_id"] = correlation_id
        token = request_id_context.set(correlation_id)
        started_at = perf_counter()
        status: int | None = None

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = correlation_id
            await send(message)

        event = "api.request.completed"
        try:
            try:
                await self.app(scope, receive, send_with_id)
            except Exception as error:
                if status is not None:
                    raise
                # Fallback for failures outside the inner error boundary (e.g. middleware).
                response = unexpected_problem(error, correlation_id)
                await response(scope, receive, send_with_id)
        except BaseException:
            event = "api.request.interrupted"
            raise
        finally:
            try:
                logger.info(
                    event,
                    extra={
                        "method": scope["method"],
                        "status": status,
                        "duration_ms": round((perf_counter() - started_at) * 1000, 2),
                    },
                )
            finally:
                request_id_context.reset(token)


class UnexpectedErrorMiddleware:
    """Handle failures before response start, inside CORS, without server double logging."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def track_start(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, track_start)
        except Exception as error:
            if started:
                # Streaming/background failures cannot change the committed HTTP response.
                raise
            response = unexpected_problem(error, request_id())
            await response(scope, receive, send)


class ProblemCORSMiddleware(CORSMiddleware):
    def preflight_response(self, request_headers: Headers) -> Response:
        response = super().preflight_response(request_headers)
        if response.status_code != 400:
            return response
        headers = {
            key: value
            for key, value in response.headers.items()
            if key.lower() not in {"content-type", "content-length"}
        }
        return status_problem(400, request_id(), headers)
