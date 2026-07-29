from functools import lru_cache

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "catalog-api"
    environment: str = "development"
    host: str = "0.0.0.0"
    port: int = 8080
    region: str = "local"

    database_url: str = "postgresql://root@localhost:26257/catalog?sslmode=disable"
    database_pool_min: int = 2
    database_pool_max: int = 20
    database_query_timeout_seconds: float = 5.0
    follower_reads_enabled: bool = True
    follower_read_staleness: str = "4.8s"

    redis_url: str = "redis://localhost:6379/0"
    redis_required_for_readiness: bool = True
    redis_timeout_seconds: float = 1.0

    cache_product_ttl_seconds: int = 300
    cache_list_first_page_ttl_seconds: int = 60
    cache_list_deep_page_ttl_seconds: int = 30
    cache_jitter_seconds: int = 15
    cache_namespace_version_key: str = "catalog:v1:namespace"
    cache_namespace_version_ttl_seconds: int = 86_400
    cache_categories_ttl_seconds: int = 300
    cache_lock_seconds: int = 5

    request_timeout_seconds: float = 30.0
    max_request_body_bytes: int = 1_048_576

    metrics_enabled: bool = True
    metrics_allowed_ips: str = ""

    jwt_enabled: bool = False
    jwt_issuer: str = ""
    jwt_audience: str = ""
    jwt_jwks_url: str = ""
    jwt_required_scopes_write: str = "catalog:write,catalog:admin"
    dev_auth_bypass: bool = True
    dev_admin_token: str = "dev-admin-token"

    cors_origins: str = "*"
    rate_limit_reads_per_minute: int = 600
    rate_limit_writes_per_minute: int = 60
    rate_limit_fail_closed_on_write: bool = False
    rate_limit_fail_closed_on_read: bool = False
    trusted_proxy_ips: str = "127.0.0.1"
    trust_forwarded_for: bool = True

    @computed_field  # type: ignore[prop-decorator]
    @property
    def trusted_proxy_ip_set(self) -> set[str]:
        return {item.strip() for item in self.trusted_proxy_ips.split(",") if item.strip()}

    @computed_field  # type: ignore[prop-decorator]
    @property
    def metrics_allowed_ip_set(self) -> set[str]:
        return {item.strip() for item in self.metrics_allowed_ips.split(",") if item.strip()}

    cursor_secret: str = Field(default="change-me-in-production-cursor-secret")
    cursor_ttl_seconds: int = 3600

    otel_exporter_otlp_endpoint: str = ""
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
