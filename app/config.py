from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    bot_token: str = ""
    telegram_mode: str = "polling"
    webhook_url: str = ""
    webhook_secret: str = ""

    max_download_mb: float = 45.0
    request_timeout: float = 20.0
    rate_limit_per_minute: int = 6
    max_concurrent_downloads: int = 4
    temp_dir: str = ""

    tiktok_cookies: str = ""
    instagram_cookies: str = ""

    # Use d4vinci's Scrapling stealth browser for Instagram pages behind
    # Cloudflare/login walls. Heavy: needs scrapling[fetchers] + browser install.
    stealth_fallback: bool = False

    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
