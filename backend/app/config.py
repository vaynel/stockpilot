from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    database_url: str
    # Fernet key that encrypts broker keys and tokens at rest.
    credential_key: str
    # first_user: sign-up works only while no user exists. open: anyone who reaches the server. closed: nobody.
    signup_mode: str = "first_user"
    session_hours: int = 12
    # Set true behind HTTPS so the browser sends the session cookie only over TLS.
    cookie_secure: bool = False
    # Minute bars for backtests. The indices are named myfin-ohlcv-min-YYYYMM.
    elasticsearch_url: str = "http://127.0.0.1:9200"
    # Bars read from Elasticsearch are kept here by symbol and month, so a second backtest does not read them again.
    bar_cache_dir: str = "/var/cache/stockpilot/bars"


@lru_cache
def settings() -> Settings:
    return Settings()
