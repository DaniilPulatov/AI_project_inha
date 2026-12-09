"""Consistent error format: {"error": {"code", "message", "details"}}."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.core.predictor import ForecastError


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def _body(status: int, code: str, message: str, details: Any = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message, "details": details}})


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api(_: Request, e: ApiError):
        return _body(e.status, e.code, e.message, e.details)

    @app.exception_handler(ForecastError)
    async def _forecast(_: Request, e: ForecastError):
        return _body(e.status, e.code, e.message, e.details)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, e: RequestValidationError):
        details = [{"loc": list(err["loc"]), "msg": err["msg"]} for err in e.errors()[:50]]
        return _body(422, "validation_error", "request does not match the schema", details)

    @app.exception_handler(HTTPException)
    async def _http(_: Request, e: HTTPException):
        return _body(e.status_code, "http_error", str(e.detail))
