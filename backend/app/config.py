from datetime import date
from decimal import Decimal
from functools import lru_cache

from pydantic import Field

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    database_url: str
    # Fernet key that encrypts broker keys and tokens at rest.
    credential_key: str
    # first_user: sign-up works only while no user exists. open: anyone who reaches the server. closed: nobody.
    signup_mode: str = "first_user"
    audit_admin_user_ids: set[int] = set()
    session_hours: int = 12
    # Set true behind HTTPS so the browser sends the session cookie only over TLS.
    cookie_secure: bool = False
    # Minute bars for backtests. The indices are named myfin-ohlcv-min-YYYYMM.
    elasticsearch_url: str = "http://127.0.0.1:9200"
    # Bars read from Elasticsearch are kept here by symbol and month, so a second backtest does not read them again.
    bar_cache_dir: str = "/var/cache/stockpilot/bars"
    # A theme leads a day only when at least this much was traded in its stocks by 09:30 (app/market/open_money.py).
    # 0 lets every theme through. 30 billion won keeps out a small theme that is only far above a small usual.
    leading_theme_min_krw: int = 30_000_000_000
    # Orders to Kiwoom leave the server only when this is true (KIWOOM_ORDERS_ENABLED=true). Off, no order or cancel is sent to Kiwoom.
    kiwoom_orders_enabled: bool = False
    paper_stop_start: date | None = None
    paper_stop_loss_pct: Decimal | None = Field(default=None, gt=0, lt=100)


@lru_cache
def settings() -> Settings:
    return Settings()
