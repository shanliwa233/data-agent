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
    #: 平台后台任务（看板订阅、导出）的服内令牌；与认证中心 `uniauth.internal.token` 对齐
    internal_service_token: SecretStr = SecretStr("dev-service-token")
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
    #: 主/轻量模型名；这里是唯一真相，启动时单向同步进 `model_config`（库不反向覆盖）。
    llm_primary_model: str = ""
    llm_lite_model: str = ""
    #: 为空只在本进程采集 span；配置后按 OTLP/HTTP 批量导出（docs/03 §8.3）
    otel_exporter_otlp_endpoint: str = ""
    #: 头部采样率：本地 1.0，生产建议 0.1；错误链路靠 Collector tail sampling 保
    otel_trace_sample_ratio: float = Field(default=1.0, ge=0.0, le=1.0)
    #: 资源属性里的环境标识，Grafana / Langfuse 按它过滤
    otel_deployment_environment: str = "local"

    #: 观测页嵌入地址（P2-25）：观测栈独立 compose，端口与业务不同，故走配置而非写死
    grafana_url: str = "http://localhost:3010"
    grafana_dashboard_uid: str = "t2sql-business"
    langfuse_url: str = "http://localhost:3011"
    loki_url: str = "http://localhost:13101"
    tempo_url: str = "http://localhost:3201"

    #: 结果缓存 TTL（秒）：键含 policy_hash，权限收紧即失效；再长会让「刚改的数据看不见」
    result_cache_ttl: int = Field(default=300, ge=0, le=900)

    #: 单次问数整链路硬超时（秒）：必须大于现网 P95（17s），又要小于用户弃等时间。
    #: 超时按 `ASK_TIMEOUT` 收口，不能让它退化成「没有终态的挂起」。
    ask_timeout_seconds: float = Field(default=90.0, ge=5.0, le=600.0)
    #: 巡检兜底阈值（秒）：任务是异步跑的，超时机制本身失效（事件循环被卡、进程被挂起）
    #: 时，靠外围按 `query_log.created_at` 把僵尸行标成 timeout 并释放并发槽。
    ask_stale_seconds: float = Field(default=180.0, ge=30.0, le=3600.0)

    #: 对象存储（MinIO / S3 兼容）：只用于导出文件，7 天过期
    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = "insightql"
    minio_secret_key: SecretStr = SecretStr("dev_minio_pwd")
    minio_bucket: str = "insightql"
    minio_secure: bool = False
    export_ttl_days: int = Field(default=7, ge=1, le=30)
    export_row_limit: int = Field(default=100_000, ge=1_000, le=1_000_000)

    #: 看板订阅调度：后台循环间隔（秒）与单轮最多处理条数
    dashboard_scheduler_interval: int = Field(default=30, ge=5, le=300)
    dashboard_scheduler_batch: int = Field(default=10, ge=1, le=100)

    #: 通道凭据：留空即 dry-run，只记录不发送；真实群机器人填 webhook secret
    feishu_sign_secret: SecretStr = SecretStr("")
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from: str = ""

    #: 微信小程序：appid 留空即视为「未接入」，登录直接 503，不假装成功
    mp_appid: str = ""
    mp_secret_ref: str = "kms://mp/wechat"
    #: 本地 / 体验版用「账号密码 → 授权码 + PKCE」换令牌；正式版必须关闭
    mp_dev_login: bool = False
    #: 结果卡快照保留天数（超期不再可回看，避免把结果集长期留在库里）
    mp_card_ttl_days: int = Field(default=7, ge=1, le=30)
    #: 控制台历史回放读同一份快照，但保留期比小程序松：历史页默认回溯 30 天
    query_card_ttl_days: int = Field(default=30, ge=1, le=180)

    console_url: str = "http://localhost:5173"
    oauth_scope: str = "openid profile text2sql.read"
    refresh_cookie_name: str = "insightql_refresh"
    pkce_cookie_name: str = "insightql_pkce"
    state_cookie_name: str = "insightql_state"
    cookie_secure: bool = False
    refresh_ttl_seconds: int = Field(default=8 * 3600, ge=60)
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://localhost:5174",
        "http://localhost:5175",
    ]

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
