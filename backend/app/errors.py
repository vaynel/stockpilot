from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ApiError(Exception):
    """The error body every screen API shares: code, field, retryable. detail is an optional broker message."""

    def __init__(self, status: int, code: str, field: str | None = None, retryable: bool = False, detail: str | None = None):
        self.status = status
        self.body = {"code": code, "field": field, "retryable": retryable}
        if detail:
            self.body["detail"] = detail


async def api_error_handler(_: Request, error: ApiError):
    return JSONResponse(error.body, status_code=error.status)


async def validation_handler(_: Request, error: RequestValidationError):
    first = error.errors()[0]
    field = next((str(part) for part in reversed(first["loc"]) if part not in ("body", "query", "path")), None)
    return JSONResponse({"code": "invalid_input", "field": field, "retryable": False}, status_code=422)
