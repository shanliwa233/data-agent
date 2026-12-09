"""语义层五张表与语义版本可解释字段

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-09 16:00:00

字段与 COMMENT 严格照 docs/02 §12.2.3 / §12.2.4；`query_log.mdl_version` 为 P1 W5
新增列，用于回答「这次问数用了哪版 MDL」（docs/02 §12.2.2 已同步）。
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEMANTIC_DDL = """
CREATE TABLE t2sql.semantic_model (
  id            bigserial PRIMARY KEY,
  datasource_id bigint      NOT NULL REFERENCES t2sql.datasource (id),
  version       int         NOT NULL,
  status        varchar(16) NOT NULL DEFAULT 'draft',
  mdl           jsonb       NOT NULL,
  changelog     text,
  published_by  varchar(64),
  published_at  timestamptz,
  created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_semantic_model ON t2sql.semantic_model (datasource_id, version);
CREATE INDEX ix_semantic_status ON t2sql.semantic_model (datasource_id, status);

COMMENT ON TABLE  t2sql.semantic_model IS '语义模型版本：一个数据源一套 MDL，发布即新版本，旧版本可回滚';
COMMENT ON COLUMN t2sql.semantic_model.version IS '版本号，从 1 递增，只增不改';
COMMENT ON COLUMN t2sql.semantic_model.status IS '状态：draft 草稿 / published 生效 / archived 归档';
COMMENT ON COLUMN t2sql.semantic_model.mdl IS 'MDL 正文（实体、度量、口径、层级、同义词的结构化描述）';
COMMENT ON COLUMN t2sql.semantic_model.changelog IS '本次变更说明，发布时必填';
COMMENT ON COLUMN t2sql.semantic_model.published_by IS '发布人主体 ID';

CREATE TABLE t2sql.metric (
  id                bigserial PRIMARY KEY,
  semantic_model_id bigint       NOT NULL REFERENCES t2sql.semantic_model (id),
  code              varchar(64)  NOT NULL,
  name              varchar(64)  NOT NULL,
  definition        text         NOT NULL,
  expr              text         NOT NULL,
  depends_tables    text[]       NOT NULL DEFAULT '{}',
  unit              varchar(16),
  status            smallint     NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX ux_metric_code ON t2sql.metric (semantic_model_id, code);
CREATE INDEX ix_metric_depends ON t2sql.metric USING gin (depends_tables);

COMMENT ON TABLE  t2sql.metric IS '指标定义：Text2SQL 的口径真相，模型只能引用不能自造聚合';
COMMENT ON COLUMN t2sql.metric.code IS '指标编码，如 gmv_paid、uv_enter';
COMMENT ON COLUMN t2sql.metric.name IS '指标中文名，如 支付 GMV';
COMMENT ON COLUMN t2sql.metric.definition IS '口径说明（业务语言）：统计什么、含不含退款、按哪个时间归属';
COMMENT ON COLUMN t2sql.metric.expr IS '聚合表达式片段，如 sum(pay_amount)，生成 SQL 时拼进 SELECT';
COMMENT ON COLUMN t2sql.metric.depends_tables IS '依赖表名数组，用于选表与权限校验';
COMMENT ON COLUMN t2sql.metric.unit IS '单位：元 / 单 / 人 / %';
COMMENT ON COLUMN t2sql.metric.status IS '状态：1 启用 / 0 停用';

CREATE TABLE t2sql.term (
  id            bigserial PRIMARY KEY,
  datasource_id bigint      NOT NULL REFERENCES t2sql.datasource (id),
  word          varchar(64) NOT NULL,
  synonyms      text[]      NOT NULL DEFAULT '{}',
  target_type   varchar(16) NOT NULL,
  target_ref    varchar(128) NOT NULL,
  status        smallint    NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX ux_term ON t2sql.term (datasource_id, word);

COMMENT ON TABLE  t2sql.term IS '业务术语与同义词：解决「达人带货额」和「主播 GMV」是同一个指标的问题';
COMMENT ON COLUMN t2sql.term.word IS '标准词，如 支付GMV';
COMMENT ON COLUMN t2sql.term.synonyms IS '同义词数组，如 {成交额,带货额,GMV}';
COMMENT ON COLUMN t2sql.term.target_type IS '指向类型：metric 指标 / column 字段 / table 表';
COMMENT ON COLUMN t2sql.term.target_ref IS '指向对象引用，如 metric:gmv_paid';
COMMENT ON COLUMN t2sql.term.status IS '状态：1 生效 / 0 停用';

CREATE TABLE t2sql.join_path (
  id                bigserial PRIMARY KEY,
  semantic_model_id bigint       NOT NULL REFERENCES t2sql.semantic_model (id),
  left_table        varchar(128) NOT NULL,
  left_column       varchar(128) NOT NULL,
  right_table       varchar(128) NOT NULL,
  right_column      varchar(128) NOT NULL,
  join_type         varchar(8)   NOT NULL DEFAULT 'left',
  priority          smallint     NOT NULL DEFAULT 100,
  note              varchar(255)
);
CREATE INDEX ix_join_path_model ON t2sql.join_path (semantic_model_id);
CREATE INDEX ix_join_path_pair ON t2sql.join_path (semantic_model_id, left_table, right_table);

COMMENT ON TABLE  t2sql.join_path IS '表间关联路径：多表问数只允许走这里声明的边，避免笛卡尔积';
COMMENT ON COLUMN t2sql.join_path.left_table IS '左表名';
COMMENT ON COLUMN t2sql.join_path.left_column IS '左表关联列';
COMMENT ON COLUMN t2sql.join_path.right_table IS '右表名';
COMMENT ON COLUMN t2sql.join_path.right_column IS '右表关联列';
COMMENT ON COLUMN t2sql.join_path.join_type IS '连接类型：left / inner';
COMMENT ON COLUMN t2sql.join_path.priority IS '优先级，数值小者优先；同两表存在多条路径时按此选择';
COMMENT ON COLUMN t2sql.join_path.note IS '路径说明，如「订单归属场次，按支付时间对齐」';

CREATE TABLE t2sql.sample_qa (
  id            bigserial PRIMARY KEY,
  datasource_id bigint      NOT NULL REFERENCES t2sql.datasource (id),
  question      text        NOT NULL,
  sql_text      text        NOT NULL,
  tables        text[]      NOT NULL DEFAULT '{}',
  difficulty    smallint    NOT NULL DEFAULT 1,
  source        varchar(16) NOT NULL DEFAULT 'manual',
  enabled       boolean     NOT NULL DEFAULT true,
  created_by    varchar(64),
  created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_sample_ds ON t2sql.sample_qa (datasource_id, enabled);

COMMENT ON TABLE  t2sql.sample_qa IS 'Few-shot 样例库：问句与标准 SQL 的配对，按向量召回后拼进 Prompt';
COMMENT ON COLUMN t2sql.sample_qa.question IS '自然语言问题原文';
COMMENT ON COLUMN t2sql.sample_qa.sql_text IS '标准 SQL，必须可执行且口径正确';
COMMENT ON COLUMN t2sql.sample_qa.tables IS '涉及表名数组，用于按选表结果过滤样例';
COMMENT ON COLUMN t2sql.sample_qa.difficulty IS '难度：1 单表 / 2 多表 / 3 多表加口径与时间窗';
COMMENT ON COLUMN t2sql.sample_qa.source IS '来源：manual 人工录入 / feedback 由纠错沉淀';
COMMENT ON COLUMN t2sql.sample_qa.enabled IS '是否参与召回';

ALTER TABLE t2sql.query_log ADD COLUMN mdl_version varchar(16);

COMMENT ON COLUMN t2sql.query_log.mdl_version IS '本次问数使用的语义模型版本，如 v3；用于回答「当时按哪版口径出的结果」';
"""


def upgrade() -> None:
    op.execute(SEMANTIC_DDL)


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE t2sql.query_log DROP COLUMN IF EXISTS mdl_version;
        DROP TABLE IF EXISTS t2sql.sample_qa;
        DROP TABLE IF EXISTS t2sql.join_path;
        DROP TABLE IF EXISTS t2sql.term;
        DROP TABLE IF EXISTS t2sql.metric;
        DROP TABLE IF EXISTS t2sql.semantic_model;
        """
    )