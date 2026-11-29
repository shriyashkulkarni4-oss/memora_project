"""Stable JSON error responses for every API route."""

import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

ERROR_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    409: "CONFLICT",
    413: "PAYLOAD_TOO_LARGE",
    415: "UNSUPPORTED_MEDIA_TYPE",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
    500: "INTERNAL_ERROR",
    503: "SERVICE_UNAVAILABLE",
}


def error_payload(
    status_code: int,
    message: str,
    details: dict[str, Any] | list[Any] | None = None,
) -> dict[str, Any]:
    return {
        "error": {
            "code": ERROR_CODES.get(status_code, "REQUEST_FAILED"),
            "message": message,
            "details": details,
        }
    }


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def http_error_handler(
        _request: Request, exception: HTTPException
    ) -> JSONResponse:
        detail = exception.detail
        message = detail if isinstance(detail, str) else "Request failed"
        details = None if isinstance(detail, str) else jsonable_encoder(detail)
        return JSONResponse(
            status_code=exception.status_code,
            content=error_payload(exception.status_code, message, details),
            headers=exception.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exception: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=error_payload(
                422,
                "Request validation failed",
                jsonable_encoder(exception.errors()),
            ),
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(
        _request: Request, exception: Exception
    ) -> JSONResponse:
        logger.exception("Unhandled API exception: %s", exception)
        return JSONResponse(
            status_code=500,
            content=error_payload(
                500,
                "Internal server error",
            ),
        )
