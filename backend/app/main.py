from pathlib import Path
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from .config import settings as app_settings

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from .routers import intraday_investors, stock_prices
from . import apidoc
from .auth import read_only, same_origin, signed_in_user
from .errors import ApiError, api_error_handler, validation_handler
from .routers import accounts, audit, daytrade, disclosures, history, notes, notifications, plans, records, reports, research, cashflows, factors, services, settings, strategies, trading, trials, users

# The interactive document shows every route, so it is served by hand below, to signed-in users only.
app = FastAPI(title="StockPilot API", version="0.1.0", docs_url=None, openapi_url=None, redoc_url=None, dependencies=[Depends(same_origin), Depends(read_only)])
app.add_exception_handler(ApiError, api_error_handler)
app.add_exception_handler(RequestValidationError, validation_handler)
app.include_router(users.router, prefix="/api")
app.include_router(factors.router, prefix="/api")
app.include_router(settings.router, prefix="/api")
app.include_router(services.router, prefix="/api")
app.include_router(cashflows.router, prefix="/api")
app.include_router(accounts.router, prefix="/api")
app.include_router(history.router, prefix="/api")
app.include_router(records.router, prefix="/api")
app.include_router(stock_prices.router, prefix="/api")
app.include_router(intraday_investors.router, prefix="/api")
app.include_router(strategies.router, prefix="/api")
app.include_router(trials.router, prefix="/api")
app.include_router(research.router, prefix="/api")
app.include_router(plans.router, prefix="/api")
app.include_router(notes.router, prefix="/api")
app.include_router(reports.router, prefix="/api")
app.include_router(disclosures.router, prefix="/api")
app.include_router(trading.router, prefix="/api")
app.include_router(daytrade.router, prefix="/api")
app.include_router(audit.router, prefix="/api")
app.include_router(notifications.router, prefix="/api")


@app.on_event("startup")
def mark_interrupted_backtests() -> None:
    from .backtest import service
    from .db import session_factory

    with session_factory()() as db:
        service.abandon_unfinished(db)
        try:  # the trials of rule combinations run the same way. A database without their table yet has none to mark.
            from .backtest import trials
            trials.abandon_unfinished(db)
        except Exception:  # noqa: BLE001
            db.rollback()


def openapi() -> dict:
    """FastAPI's document of the routes, with the Korean text of apidoc.py put in. Made once."""
    if not app.openapi_schema:
        from fastapi.openapi.utils import get_openapi
        app.openapi_schema = apidoc.describe(app, get_openapi(title=app.title, version=app.version, routes=app.routes))
    return app.openapi_schema


app.openapi = openapi
# Swagger UI itself: a script and a style sheet without any data. The page and the document need the login.
app.mount("/api/docs/static", StaticFiles(directory=Path(__file__).parent / "static" / "swagger"), name="swagger")
DOCS_PAGE = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>StockPilot API</title>
<link rel="stylesheet" href="/api/docs/static/swagger-ui.css">
</head>
<body>
<div id="swagger-ui"></div>
<script src="/api/docs/static/swagger-ui-bundle.js"></script>
<script src="/api/docs/static/init.js"></script>
</body>
</html>
"""


@app.get("/api/openapi.json", include_in_schema=False)
def openapi_document(_=Depends(signed_in_user)):
    return app.openapi()


@app.get("/api/docs", include_in_schema=False, response_class=HTMLResponse)
def docs(_=Depends(signed_in_user)):
    return DOCS_PAGE


class Health(BaseModel):
    status: Literal["ok"]


@lru_cache
def health_engine():
    return create_engine(app_settings().database_url, poolclass=NullPool,
                         connect_args={"connect_timeout": 2, "options": "-c statement_timeout=1500"})


@app.get("/api/health", response_model=Health)
def health():
    try:
        with health_engine().connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise ApiError(503, "service_unavailable", retryable=True) from None
    return Health(status="ok")
