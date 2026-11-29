from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError

from .auth import same_origin
from .errors import ApiError, api_error_handler, validation_handler
from .routers import accounts, history, records, users

app = FastAPI(title="StockPilot API", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None, dependencies=[Depends(same_origin)])
app.add_exception_handler(ApiError, api_error_handler)
app.add_exception_handler(RequestValidationError, validation_handler)
app.include_router(users.router, prefix="/api")
app.include_router(accounts.router, prefix="/api")
app.include_router(history.router, prefix="/api")
app.include_router(records.router, prefix="/api")


@app.get("/api/health")
def health():
    return {"status": "ok"}
