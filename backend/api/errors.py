"""The contract's error envelope (§2.1) for every non-2xx response."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException

from backend.api.camera import mask_credentials
from backend.core.models import ActionError
from backend.shared.schemas import ApiError, ApiErrorBody
from backend.shared.types import SourceError

log = logging.getLogger(__name__)

STATUS_BY_CODE = {
    "not_found": 404,
    "recipe_not_found": 404,
    "steak_not_found": 404,
    "session_running": 409,
    "session_not_running": 409,
    "invalid_action": 409,
    "mode_mismatch": 409,
    "ingest_busy": 409,
    "validation_error": 422,
    "zones_invalid": 422,
    "source_invalid": 422,
    "camera_unavailable": 503,
    "no_frame": 503,
    "vision_unavailable": 503,
    "tts_unavailable": 503,
    "internal_error": 500,
}


class ApiException(Exception):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def validation_details(exc: ValidationError | RequestValidationError) -> dict[str, Any]:
    """Location, message and type only: the rejected input may contain camera credentials."""
    return {
        "errors": [
            {"loc": list(e["loc"]), "msg": mask_credentials(e["msg"]), "type": e["type"]}
            for e in exc.errors()
        ]
    }


def _response(code: str, message: str, details: dict[str, Any], status: int | None = None) -> JSONResponse:
    body = ApiError(error=ApiErrorBody(code=code, message=message, details=details))
    return JSONResponse(body.model_dump(mode="json"), status or STATUS_BY_CODE.get(code, 500))


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiException)
    async def api_error(_: Request, exc: ApiException) -> JSONResponse:
        return _response(exc.code, exc.message, exc.details)

    @app.exception_handler(ActionError)
    async def action_error(_: Request, exc: ActionError) -> JSONResponse:
        return _response(exc.code, exc.message, {})

    @app.exception_handler(SourceError)
    async def source_error(_: Request, exc: SourceError) -> JSONResponse:
        code = exc.code if exc.code in STATUS_BY_CODE else "camera_unavailable"
        return _response(code, mask_credentials(exc.message), {})

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return _response("validation_error", "Request is invalid.", validation_details(exc))

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        code = "not_found" if exc.status_code < 500 else "internal_error"
        return _response(code, str(exc.detail), {}, exc.status_code)

    @app.exception_handler(Exception)
    async def internal_error(_: Request, exc: Exception) -> JSONResponse:
        log.error("Unhandled error", exc_info=exc)
        return _response("internal_error", "Something went wrong on the server.", {})
