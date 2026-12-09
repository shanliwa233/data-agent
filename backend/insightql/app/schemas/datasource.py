"""数据源与 Schema 同步的请求/响应模型（docs/02 §4.1–4.2、§12.2.2）。"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{2,31}$")
_DB_TYPES = {"mysql", "doris", "clickhouse", "postgres"}


class DatasourceCreate(BaseModel):
    """接入表单只收连接与限额，不收明文口令（口令在 KMS）。"""

    code: str = Field(description="数据源编码，问数请求里引用，如 live_dw")
    name: str = Field(max_length=64, description="展示名称")
    db_type: str = Field(
        default="mysql", description="库类型：mysql / doris / clickhouse / postgres"
    )
    host: str = Field(max_length=128)
    port: int = Field(ge=1, le=65535)
    db_name: str = Field(max_length=64)
    account_mode: Literal["readonly", "sso"] = Field(default="readonly")
    secret_ref: str = Field(max_length=128, description="KMS 引用，如 kms://ds/live_dw_ro")
    max_rows: int = Field(default=5000, ge=1, le=10000, description="单次返回行数上限")
    query_timeout_s: int = Field(default=30, ge=1, le=300)

    @field_validator("code")
    @classmethod
    def validate_code(cls, value: str) -> str:
        if not _CODE_PATTERN.match(value):
            raise ValueError("编码需 3-32 位小写字母开头，仅含小写字母、数字与下划线")
        return value

    @field_validator("db_type")
    @classmethod
    def validate_db_type(cls, value: str) -> str:
        lowered = value.lower()
        if lowered not in _DB_TYPES:
            raise ValueError(f"不支持的库类型：{value}")
        return lowered

    @field_validator("secret_ref")
    @classmethod
    def validate_secret_ref(cls, value: str) -> str:
        if not value.startswith("kms://"):
            raise ValueError("凭据必须是 KMS 引用，禁止明文口令")
        return value

    @field_validator("max_rows")
    @classmethod
    def clamp_max_rows(cls, value: int) -> int:
        """硬上限 10000：导出走异步任务，不受此限（红线 5）。"""
        return min(value, 10000)


class DatasourceOut(BaseModel):
    """对外视图：只有引用，没有口令；`secret_ref` 供管理员核对是否配错。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    db_type: str
    host: str
    port: int
    db_name: str
    account_mode: str
    secret_ref: str
    max_rows: int
    query_timeout_s: int
    status: int
    last_sync_at: datetime | None
    created_by: str
    created_at: datetime
    updated_at: datetime


class ConnectionTestResult(BaseModel):
    """连通性测试结果：只回显库版本与可见表数，不回显连接串。"""

    ok: bool
    latency_ms: int
    server_version: str
    database: str
    visible_tables: int
    message: str


class ColumnMetaOut(BaseModel):
    column_name: str
    data_type: str
    column_comment: str | None
    is_nullable: bool
    is_partition: bool
    distinct_est: int | None
    is_sensitive: bool
    mask_rule: str | None


class TableMetaOut(BaseModel):
    table_name: str
    table_comment: str | None
    table_type: str
    row_count_est: int | None
    sensitive_level: int
    column_count: int
    columns: list[ColumnMetaOut] = Field(default_factory=list)


class TableChangeOut(BaseModel):
    """单表 diff：列级增删改逐条列出，前端直接渲染。"""

    table_name: str
    added_columns: list[str] = Field(default_factory=list)
    removed_columns: list[str] = Field(default_factory=list)
    changed_columns: list[str] = Field(default_factory=list)
    comment_changed: bool = False


class SyncDiff(BaseModel):
    """一次同步的结果摘要：新增/下线表 + 表内列变化，空 diff 说明元数据没动。"""

    datasource_id: int
    datasource_code: str
    synced_at: datetime
    total_tables: int
    total_columns: int
    added_tables: list[str] = Field(default_factory=list)
    removed_tables: list[str] = Field(default_factory=list)
    changed_tables: list[TableChangeOut] = Field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not (self.added_tables or self.removed_tables or self.changed_tables)


class DataScopeOut(BaseModel):
    """认证中心 data-scope 的转发视图；平台不自造行级条件。"""

    datasource: str
    tables: list[str]
    deny_tables: list[str] = []
    row_filter: str | None
    deny_columns: list[str]
    mask_columns: dict[str, str]
    policy_hash: str
    expires_in: int
    cached: bool = False
