from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    database_url: str
    jwt_secret: str | None = None
    access_token_ttl_seconds: int = 600
    refresh_token_ttl_seconds: int = 2_592_000
    login_rate_limit_attempts: int = 10
    login_rate_limit_window_seconds: int = 900
    max_ingest_batch_size: int = 100

    # Read-only collector configuration. Credentials are injected only by the
    # deployment secret store; no token is required for public GitHub metadata.
    github_api_token: str = ""
    github_repositories: str = ""
    collector_timeout_seconds: float = 15.0
    subscription_raw_url: str = (
        "https://raw.githubusercontent.com/gmvpn/gmvpn-subscription/gh-pages/subscription.txt"
    )
    subscription_max_bytes: int = 5_000_000

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )


settings = Settings()
