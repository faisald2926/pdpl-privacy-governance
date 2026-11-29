"""One error envelope for every API failure: `{"error": {code, message_key, params, details}}`."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.i18n import MessageParams
from app.core.logging import exception_fields

log = structlog.get_logger(__name__)

_STATUS_CODES = {
    400: "bad_request",
    401: "not_authenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "validation_error",
    429: "too_many_requests",
}


class ApiError(Exception):
    """An expected failure with a stable machine code; the UI translates `errors.<code>`."""

    def __init__(
        self,
        status_code: int,
        code: str,
        params: MessageParams | None = None,
        *,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.params: MessageParams = params or {}
        self.details = details
        self.headers = headers


class ErrorInfo(BaseModel):
    code: str
    message_key: str
    params: MessageParams = {}
    details: Any = None


class ErrorEnvelope(BaseModel):
    """Documented shape of every error response."""

    error: ErrorInfo


def error_response(
    status_code: int,
    code: str,
    params: MessageParams | None = None,
    *,
    details: Any = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    info = ErrorInfo(code=code, message_key=f"errors.{code}", params=params or {}, details=details)
    return JSONResponse(
        status_code=status_code,
        content=ErrorEnvelope(error=info).model_dump(mode="json"),
        headers=headers,
    )


def not_found(entity: str) -> ApiError:
    return ApiError(404, "not_found", {"entity": entity})


def _validation_details(exc: RequestValidationError) -> list[dict[str, Any]]:
    # Never echo the submitted input back: it may contain personal data or secrets.
    return [
        {"loc": list(err.get("loc", ())), "type": err.get("type"), "msg": err.get("msg")}
        for err in exc.errors()
    ]


async def _handle(_: Request, exc: Exception) -> JSONResponse:
    """Every failure leaves the API in the same envelope."""
    if isinstance(exc, ApiError):
        return error_response(
            exc.status_code, exc.code, exc.params, details=exc.details, headers=exc.headers
        )
    if isinstance(exc, RequestValidationError):
        return error_response(422, "validation_error", details=_validation_details(exc))
    if isinstance(exc, StarletteHTTPException):
        code = _STATUS_CODES.get(exc.status_code, f"http_{exc.status_code}")
        return error_response(exc.status_code, code, headers=exc.headers)
    log.error("unhandled_error", **exception_fields(exc))
    return error_response(500, "internal_error")


def install_error_handlers(app: FastAPI) -> None:
    for exc_type in (ApiError, RequestValidationError, StarletteHTTPException, Exception):
        app.add_exception_handler(exc_type, _handle)
