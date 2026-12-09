"""语义层与知识库的请求/响应模型（P1 W5）。

MDL 是唯一口径来源：结构化字段在这里做**形状**校验，业务规则（聚合片段、声明的 Join 边）
在 `services.mdl` 里校验；两层都过才允许发布。
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DimensionType = Literal["categorical", "time", "number"]
JoinType = Literal["left", "inner"]
TermTargetType = Literal["metric", "column", "table"]
ModelStatus = Literal["draft", "published", "archived"]

_CODE_PATTERN = r"^[a-z][a-z0-9_]{1,63}$"
_TARGET_PREFIX: dict[str, str] = {"metric": "metric:", "column": "column:", "table": "table:"}


def _unique(values: list[str], label: str) -> None:
    """同一集合内不允许重名：重名会让 diff 与召回无法定位到唯一对象。"""
    seen: set[str] = set()
    duplicated: list[str] = []
    for value in values:
        if value in seen and value not in duplicated:
            duplicated.append(value)
        seen.add(value)
    if duplicated:
        raise ValueError(f"{label} 存在重复：{duplicated}")


class MdlEntity(BaseModel):
    """MDL 实体：一张可被问数的表与它的主键。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    table: str = Field(min_length=1, max_length=128)
    primary_key: str = Field(min_length=1, max_length=128)


class MdlDimension(BaseModel):
    """MDL 维度：可分组字段，`column` 用 `表.列` 形式，便于校验归属。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    column: str = Field(min_length=1, max_length=128)
    type: DimensionType = "categorical"


class MdlMetric(BaseModel):
    """MDL 指标：口径 + 聚合片段；`expr` 只能是聚合表达式，不能含子查询。"""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(pattern=_CODE_PATTERN)
    name: str = Field(min_length=1, max_length=64)
    definition: str = Field(min_length=1, max_length=500)
    expr: str = Field(min_length=1, max_length=500)
    depends_tables: list[str] = Field(default_factory=list)
    unit: str | None = Field(default=None, max_length=16)


class MdlHierarchy(BaseModel):
    """MDL 层级：同一分析路径上的维度顺序，如 类目 L1 → L2 → L3。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    levels: list[str] = Field(min_length=1)


class MdlSynonym(BaseModel):
    """MDL 同义词：口语词到指标/字段/表的指向。"""

    model_config = ConfigDict(extra="forbid")

    word: str = Field(min_length=1, max_length=64)
    target: str = Field(min_length=3, max_length=128)

    @field_validator("target")
    @classmethod
    def _target_prefixed(cls, value: str) -> str:
        if not any(value.startswith(prefix) for prefix in _TARGET_PREFIX.values()):
            raise ValueError("同义词指向必须形如 metric:gmv_paid / column:x.y / table:t")
        return value


class MdlDocument(BaseModel):
    """整份 MDL：5 个集合缺一不可，空集合也要显式给 `[]`。"""

    model_config = ConfigDict(extra="forbid")

    entities: list[MdlEntity]
    dimensions: list[MdlDimension]
    metrics: list[MdlMetric]
    hierarchies: list[MdlHierarchy]
    synonyms: list[MdlSynonym]

    @model_validator(mode="after")
    def _check_unique(self) -> MdlDocument:
        _unique([item.name for item in self.entities], "entities.name")
        _unique([item.table for item in self.entities], "entities.table")
        _unique([item.name for item in self.dimensions], "dimensions.name")
        _unique([item.code for item in self.metrics], "metrics.code")
        _unique([item.name for item in self.hierarchies], "hierarchies.name")
        _unique([item.word for item in self.synonyms], "synonyms.word")
        return self


class MdlDiffEntry(BaseModel):
    """一个变更对象：`kind` 固定 added / removed / changed。"""

    kind: Literal["added", "removed", "changed"]
    key: str
    before: dict[str, object] | None = None
    after: dict[str, object] | None = None
    fields: list[str] = Field(default_factory=list)


class MdlDiff(BaseModel):
    """版本 diff 摘要：按 5 个集合分组，前端据此渲染「新增/删除/改动」。"""

    entities: list[MdlDiffEntry] = Field(default_factory=list)
    dimensions: list[MdlDiffEntry] = Field(default_factory=list)
    metrics: list[MdlDiffEntry] = Field(default_factory=list)
    hierarchies: list[MdlDiffEntry] = Field(default_factory=list)
    synonyms: list[MdlDiffEntry] = Field(default_factory=list)

    @property
    def total(self) -> int:
        return sum(
            len(group)
            for group in (
                self.entities,
                self.dimensions,
                self.metrics,
                self.hierarchies,
                self.synonyms,
            )
        )


class ModelVersionOut(BaseModel):
    """版本列表项：不带 MDL 正文，列表接口不背大对象。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    datasource_id: int
    datasource_code: str | None = None
    version: int
    status: ModelStatus
    changelog: str | None
    published_by: str | None
    published_at: datetime | None
    created_at: datetime
    metric_count: int = 0
    join_path_count: int = 0


class ModelVersionDetail(ModelVersionOut):
    """版本详情：MDL 正文 + 相对当前生效版本的 diff。"""

    mdl: MdlDocument
    diff: MdlDiff | None = None


class PublishResult(BaseModel):
    """发布/回滚结果：新版本 + diff + 受影响指标，供前端回显与审计对账。"""

    version: ModelVersionOut
    diff: MdlDiff
    changed_metrics: list[str] = Field(default_factory=list)
    rolled_back: bool = False


class ModelCreate(BaseModel):
    """新建草稿：`mdl` 省略时复制当前生效版本，便于「改一个指标」的最小操作。"""

    datasource_id: int
    mdl: MdlDocument | None = None
    changelog: str | None = Field(default=None, max_length=1000)


class ModelUpdate(BaseModel):
    """整份替换草稿 MDL；`expected_version` 用于乐观并发，不匹配返回 409。"""

    mdl: MdlDocument
    expected_version: int | None = None


class PublishRequest(BaseModel):
    """发布：changelog 必填；`expected_version` 防止基于旧版本发布（409）。"""

    changelog: str = Field(min_length=4, max_length=1000)
    expected_version: int | None = None


class RollbackRequest(BaseModel):
    """回滚 = 旧版本 re-publish；changelog 同样必填。"""

    changelog: str = Field(min_length=4, max_length=1000)


class MetricOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    semantic_model_id: int
    code: str
    name: str
    definition: str
    expr: str
    depends_tables: list[str]
    unit: str | None
    status: int


class SemanticDatasourceOut(BaseModel):
    """语义页的数据源下拉项：只暴露 id / code / name，不带连接信息。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str


class MetricCreate(BaseModel):
    """指标新增/更新：`expr` 在服务层按 AST 校验为聚合片段。"""

    datasource_id: int
    code: str = Field(pattern=_CODE_PATTERN)
    name: str = Field(min_length=1, max_length=64)
    definition: str = Field(min_length=1, max_length=500)
    expr: str = Field(min_length=1, max_length=500)
    depends_tables: list[str] = Field(default_factory=list)
    unit: str | None = Field(default=None, max_length=16)


class TermOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    datasource_id: int
    word: str
    synonyms: list[str]
    target_type: TermTargetType
    target_ref: str
    status: int


class TermCreate(BaseModel):
    """术语：标准词 + 同义词数组 + 指向；服务层做归一与指向校验。"""

    datasource_id: int
    word: str = Field(min_length=1, max_length=64)
    synonyms: list[str] = Field(default_factory=list)
    target_type: TermTargetType
    target_ref: str = Field(min_length=3, max_length=128)
    status: int = 1

    @field_validator("status")
    @classmethod
    def _status_binary(cls, value: int) -> int:
        if value not in (0, 1):
            raise ValueError("status 只能是 0 或 1")
        return value


class JoinPathOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    semantic_model_id: int
    left_table: str
    left_column: str
    right_table: str
    right_column: str
    join_type: JoinType
    priority: int
    note: str | None


class JoinPathCreate(BaseModel):
    """Join 路径：两端必须是 MDL 已声明的实体表，未声明即拒绝。"""

    datasource_id: int
    left_table: str = Field(min_length=1, max_length=128)
    left_column: str = Field(min_length=1, max_length=128)
    right_table: str = Field(min_length=1, max_length=128)
    right_column: str = Field(min_length=1, max_length=128)
    join_type: JoinType = "left"
    priority: int = Field(default=100, ge=1, le=999)
    note: str | None = Field(default=None, max_length=255)


class SampleQaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    datasource_id: int
    question: str
    sql_text: str
    tables: list[str]
    difficulty: int
    source: str
    enabled: bool
    created_by: str | None
    created_at: datetime


class SampleQaCreate(BaseModel):
    """样例：导入前必须过 SQL 校验（单语句 SELECT、只引用已声明表）。"""

    datasource_id: int
    question: str = Field(min_length=2, max_length=500)
    sql_text: str = Field(min_length=6, max_length=4000)
    tables: list[str] = Field(default_factory=list)
    difficulty: int = Field(default=1, ge=1, le=3)
    source: Literal["manual", "feedback"] = "manual"


class SampleValidation(BaseModel):
    """导入校验结果：`ok=false` 时 `errors` 至少一条，前端逐条展示。"""

    ok: bool
    errors: list[str] = Field(default_factory=list)
    tables: list[str] = Field(default_factory=list)