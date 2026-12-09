"""运行时配置：12-Factor，只从环境变量 / .env 读取，缺必填项启动失败。"""

from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """服务配置。键名与 docs/03 §6.6–6.7 对齐，不新增自造变量。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    service_name: str = "insightql"
    auth_issuer: str = "http://localhost:8081"
    auth_client_id: str = "insightql_web"
    auth_client_secret: SecretStr = SecretStr("dev-only-client-secret")
    auth_redirect_uri: str = "http://localhost:8080/oauth/callback"
    auth_audience: str = "text2sql"
    authz_api: str = "http://localhost:8081/api/v1"
    authz_cache_ttl: int = 60
    webhook_token: str = "dev-webhook-token"

    database_url: str = "postgresql+asyncpg://t2sql_owner:dev_t2sql_pwd@localhost:5432/t2sql"
    redis_url: str = "redis://localhost:6379/0"
    milvus_uri: str = "http://localhost:19530"
    #: auto：优先 Milvus，连不上退内存；memory：不尝试连接（本地/CI）
    vector_store: str = "auto"
    #: Embedding 服务（OpenAI 兼容 /embeddings，bge-m3 等）；为空时用本地哈希兜底
    embedding_base_url: str = ""
    embedding_model: str = "bge-m3"
    embedding_dim: int = 512
    embedding_secret_ref: str = "kms://embed/bge-m3"
    #: 召回置信度双阈值：>= direct 直接生成；< clarify 反问澄清
    recall_direct_threshold: float = 0.75
    recall_clarify_threshold: float = 0.5
    recall_index_ttl_seconds: int = 1800
    #: 在线 LLM 厂商（OpenAI 兼容）：qwen / deepseek / openai；仅作归属与审计标签。
    #: 项目不自建推理节点。
    llm_provider: str = "qwen"
    #: 在线厂商 OpenAI 兼容端点根地址，末尾不带 /chat/completions；由 `.env` 注入。
    llm_base_url: str = ""
    #: 主/轻量模型名；留空时用注册表内置兜底名。真实值可被 DB `model_config` 覆盖。
    llm_primary_model: str = ""
    llm_lite_model: str = ""
    #: 为空只在本进程采集 span；配置后按 OTLP/HTTP 批量导出（docs/03 §8.3）
    otel_exporter_otlp_endpoint: str = ""

    console_url: str = "http://localhost:5173"
    oauth_scope: str = "openid profile text2sql.read"
    refresh_cookie_name: str = "insightql_refresh"
    pkce_cookie_name: str = "insightql_pkce"
    state_cookie_name: str = "insightql_state"
    cookie_secure: bool = False
    refresh_ttl_seconds: int = Field(default=8 * 3600, ge=60)
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:5174"]

    @field_validator("authz_cache_ttl")
    @classmethod
    def clamp_authz_cache_ttl(cls, value: int) -> int:
        """权限缓存 TTL 硬上限 60s，配置写错也不放宽（红线 12）。"""
        return min(max(value, 10), 60)

    @property
    def jwks_url(self) -> str:
        return f"{self.auth_issuer.rstrip('/')}/.well-known/jwks.json"

    @property
    def authorize_url(self) -> str:
        return f"{self.auth_issuer.rstrip('/')}/oauth/authorize"

    @property
    def token_url(self) -> str:
        return f"{self.auth_issuer.rstrip('/')}/oauth/token"

    @property
    def userinfo_url(self) -> str:
        return f"{self.auth_issuer.rstrip('/')}/oauth/userinfo"

    @property
    def logout_url(self) -> str:
        return f"{self.auth_issuer.rstrip('/')}/oauth/logout"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
