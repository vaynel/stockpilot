from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError

from .auth import read_only, same_origin
from .errors import ApiError, api_error_handler, validation_handler
from .routers import accounts, audit, history, notifications, records, cashflows, factors, strategies, trading, users

app = FastAPI(title="StockPilot API", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None, dependencies=[Depends(same_origin), Depends(read_only)])
app.add_exception_handler(ApiError, api_error_handler)
app.add_exception_handler(RequestValidationError, validation_handler)
app.include_router(users.router, prefix="/api")
app.include_router(factors.router, prefix="/api")
app.include_router(cashflows.router, prefix="/api")
app.include_router(accounts.router, prefix="/api")
app.include_router(history.router, prefix="/api")
app.include_router(records.router, prefix="/api")
app.include_router(strategies.router, prefix="/api")
app.include_router(trading.router, prefix="/api")
app.include_router(audit.router, prefix="/api")
app.include_router(notifications.router, prefix="/api")


@app.on_event("startup")
def mark_interrupted_backtests() -> None:
    from .backtest import service
    from .db import session_factory

    with session_factory()() as db:
        service.abandon_unfinished(db)


@app.get("/api/health")
def health():
    return {"status": "ok"}
