"""empty message

Revision ID: 0001
Revises:
Create Date: 2026-12-09 10:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 平台库 P0 九张表，字段与 COMMENT 严格照 docs/02 §12.2（§12.2.2/12.2.4/12.2.5/12.2.6/12.2.8）。
# 语义层（semantic_model/metric/term/join_path/sample_qa）、看板、评测表属 P1，本版本不建。
PLATFORM_DDL = """
CREATE SCHEMA IF NOT EXISTS t2sql;
COMMENT ON SCHEMA t2sql IS 'InsightQL 平台库：问数、语义层、运行态与审计发件箱';

CREATE TABLE t2sql.datasource (
  id               bigserial PRIMARY KEY,
  code             varchar(32)  NOT NULL,
  name             varchar(64)  NOT NULL,
  db_type          varchar(16)  NOT NULL,
  host             varchar(128) NOT NULL,
  port             int          NOT NULL,
  db_name          varchar(64)  NOT NULL,
  account_mode     varchar(16)  NOT NULL DEFAULT 'readonly',
  secret_ref       varchar(128) NOT NULL,
  max_rows         int          NOT NULL DEFAULT 5000,
  query_timeout_s  int          NOT NULL DEFAULT 30,
  status           smallint     NOT NULL DEFAULT 1,
  last_sync_at     timestamptz,
  created_by       varchar(64)  NOT NULL,
  created_at       timestamptz  NOT NULL DEFAULT now(),
  updated_at       timestamptz  NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_datasource_code ON t2sql.datasource (code);

COMMENT ON TABLE  t2sql.datasource IS '数据源：一个可被问数的库，对应一套只读账号';
COMMENT ON COLUMN t2sql.datasource.code IS '数据源编码，问数请求与 SQL 中引用，如 doris_sales';
COMMENT ON COLUMN t2sql.datasource.name IS '展示名称，如 Doris 营销分析';
COMMENT ON COLUMN t2sql.datasource.db_type IS '库类型：mysql / doris / clickhouse / postgres';
COMMENT ON COLUMN t2sql.datasource.host IS '连接地址，仅内网可达';
COMMENT ON COLUMN t2sql.datasource.port IS '端口，MySQL 3306 / Doris 9030 / ClickHouse 8123 / PG 5432';
COMMENT ON COLUMN t2sql.datasource.db_name IS '默认库名（schema）';
COMMENT ON COLUMN t2sql.datasource.account_mode IS '账号模式：readonly 固定只读账号 / sso 由认证中心换临时凭据';
COMMENT ON COLUMN t2sql.datasource.secret_ref IS '凭据在 KMS 中的引用路径，不存明文密码';
COMMENT ON COLUMN t2sql.datasource.max_rows IS '单次查询默认返回行数上限，导出走异步任务不受此限制';
COMMENT ON COLUMN t2sql.datasource.query_timeout_s IS '查询超时秒数，超时由执行服务强制中断';
COMMENT ON COLUMN t2sql.datasource.status IS '状态：1 启用 / 0 停用（停用后不再进入召回范围）';
COMMENT ON COLUMN t2sql.datasource.last_sync_at IS '最近一次元数据同步完成时间';
COMMENT ON COLUMN t2sql.datasource.created_by IS '创建人主体 ID（sub_xxx）';

CREATE TABLE t2sql.ds_table (
  id              bigserial PRIMARY KEY,
  datasource_id   bigint       NOT NULL REFERENCES t2sql.datasource (id),
  table_name      varchar(128) NOT NULL,
  table_comment   varchar(255),
  table_type      varchar(16)  NOT NULL DEFAULT 'table',
  row_count_est   bigint,
  sensitive_level smallint     NOT NULL DEFAULT 2,
  synced_at       timestamptz  NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_ds_table ON t2sql.ds_table (datasource_id, table_name);

COMMENT ON TABLE  t2sql.ds_table IS '表元数据快照：每次同步覆盖写，只保留当前版本';
COMMENT ON COLUMN t2sql.ds_table.table_name IS '物理表名，含前缀，如 dws_live_session_stat';
COMMENT ON COLUMN t2sql.ds_table.table_comment IS '表注释，直接取自数仓 COMMENT，是召回与 Prompt 的主要语义来源';
COMMENT ON COLUMN t2sql.ds_table.table_type IS '对象类型：table 实体表 / view 视图';
COMMENT ON COLUMN t2sql.ds_table.row_count_est IS '行数估算，用于判断是否需要限制扫描范围';
COMMENT ON COLUMN t2sql.ds_table.sensitive_level IS '敏感级别：1 公开 / 2 内部 / 3 敏感 / 4 机密，4 级不进 Schema 上下文';
COMMENT ON COLUMN t2sql.ds_table.synced_at IS '本行最近一次同步时间';

CREATE TABLE t2sql.ds_column (
  id             bigserial PRIMARY KEY,
  table_id       bigint       NOT NULL REFERENCES t2sql.ds_table (id),
  column_name    varchar(128) NOT NULL,
  data_type      varchar(32)  NOT NULL,
  column_comment varchar(255),
  is_nullable    boolean      NOT NULL DEFAULT true,
  is_partition   boolean      NOT NULL DEFAULT false,
  distinct_est   bigint,
  is_sensitive   boolean      NOT NULL DEFAULT false,
  mask_rule      varchar(32)
);
CREATE UNIQUE INDEX ux_ds_column ON t2sql.ds_column (table_id, column_name);

COMMENT ON TABLE  t2sql.ds_column IS '字段元数据：Schema Linking 与权限裁剪的最小单位';
COMMENT ON COLUMN t2sql.ds_column.column_name IS '物理列名，如 pay_amount';
COMMENT ON COLUMN t2sql.ds_column.data_type IS '数据类型原文，如 decimal(18,2)、varchar(64)';
COMMENT ON COLUMN t2sql.ds_column.column_comment IS '列注释，取自数仓 COMMENT；缺失时该列召回权重下调';
COMMENT ON COLUMN t2sql.ds_column.is_nullable IS '是否可空';
COMMENT ON COLUMN t2sql.ds_column.is_partition IS '是否分区键，生成 SQL 时自动补分区条件';
COMMENT ON COLUMN t2sql.ds_column.distinct_est IS '基数估算，用于判断适合做维度还是度量';
COMMENT ON COLUMN t2sql.ds_column.is_sensitive IS '是否敏感列，true 时按认证中心 deny_columns 校验';
COMMENT ON COLUMN t2sql.ds_column.mask_rule IS '脱敏规则：phone / idcard / email / name / null 不脱敏';

CREATE TABLE t2sql.prompt_template (
  id          bigserial PRIMARY KEY,
  code        varchar(48)  NOT NULL,
  name        varchar(64)  NOT NULL,
  stage       varchar(24)  NOT NULL,
  description varchar(255),
  created_at  timestamptz  NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_prompt_template ON t2sql.prompt_template (code);

COMMENT ON TABLE  t2sql.prompt_template IS 'Prompt 模板：按流水线阶段拆分，一个阶段一个模板';
COMMENT ON COLUMN t2sql.prompt_template.code IS '模板编码，如 sql_generate、schema_link';
COMMENT ON COLUMN t2sql.prompt_template.name IS '模板名称，如 SQL 生成';
COMMENT ON COLUMN t2sql.prompt_template.stage IS '所属阶段：intent / schema_link / generate / fix / insight / deny';
COMMENT ON COLUMN t2sql.prompt_template.description IS '作用说明';

CREATE TABLE t2sql.prompt_version (
  id             bigserial PRIMARY KEY,
  template_id    bigint      NOT NULL REFERENCES t2sql.prompt_template (id),
  version        int         NOT NULL,
  content        text        NOT NULL,
  variables      text[]      NOT NULL DEFAULT '{}',
  status         varchar(16) NOT NULL DEFAULT 'draft',
  canary_percent smallint    NOT NULL DEFAULT 0,
  gate_result    jsonb,
  created_by     varchar(64) NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now(),
  published_at   timestamptz
);
CREATE UNIQUE INDEX ux_prompt_version ON t2sql.prompt_version (template_id, version);

COMMENT ON TABLE  t2sql.prompt_version IS 'Prompt 版本：内容不可变，修改即新版本';
COMMENT ON COLUMN t2sql.prompt_version.version IS '版本号，从 1 递增';
COMMENT ON COLUMN t2sql.prompt_version.content IS 'Jinja2 模板正文，StrictUndefined 渲染';
COMMENT ON COLUMN t2sql.prompt_version.variables IS '允许注入的变量白名单，出现白名单外的变量直接渲染失败';
COMMENT ON COLUMN t2sql.prompt_version.status IS '状态：draft / canary 灰度 / published 生效 / archived 归档';
COMMENT ON COLUMN t2sql.prompt_version.canary_percent IS '灰度流量百分比，0 表示不灰度';
COMMENT ON COLUMN t2sql.prompt_version.gate_result IS '发布门禁结果（私有集 EX、权限回归、注入用例、成本增量）';
COMMENT ON COLUMN t2sql.prompt_version.published_at IS '生效时间，空表示从未发布';

CREATE TABLE t2sql.model_config (
  id           bigserial PRIMARY KEY,
  code         varchar(48)   NOT NULL,
  provider     varchar(24)   NOT NULL,
  endpoint     varchar(255)  NOT NULL,
  model_name   varchar(96)   NOT NULL,
  capability   varchar(24)   NOT NULL,
  params       jsonb         NOT NULL DEFAULT '{}',
  concurrency  int           NOT NULL DEFAULT 8,
  timeout_ms   int           NOT NULL DEFAULT 30000,
  price_in     numeric(10,6),
  price_out    numeric(10,6),
  secret_ref   varchar(128),
  status       varchar(16)   NOT NULL DEFAULT 'active',
  weight       smallint      NOT NULL DEFAULT 100,
  created_at   timestamptz   NOT NULL DEFAULT now(),
  updated_at   timestamptz   NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_model_config ON t2sql.model_config (code);

COMMENT ON TABLE  t2sql.model_config IS '模型注册表：推理端点、参数、价格与灰度权重';
COMMENT ON COLUMN t2sql.model_config.code IS '模型编码，如 insight-sql-v3、bge-m3';
COMMENT ON COLUMN t2sql.model_config.provider IS '供应商：在线厂商 qwen / deepseek / openai 兼容等；不自建推理';
COMMENT ON COLUMN t2sql.model_config.endpoint IS '厂商 API 地址（OpenAI 兼容）';
COMMENT ON COLUMN t2sql.model_config.model_name IS '模型名，由厂商与配置注入';
COMMENT ON COLUMN t2sql.model_config.capability IS '能力：sql_generate / embedding / rerank';
COMMENT ON COLUMN t2sql.model_config.params IS '推理参数（temperature、top_p、max_tokens）';
COMMENT ON COLUMN t2sql.model_config.concurrency IS '客户端并发上限，与厂商配额/速率匹配';
COMMENT ON COLUMN t2sql.model_config.timeout_ms IS '单次调用超时毫秒，超时触发降级链路';
COMMENT ON COLUMN t2sql.model_config.price_in IS '输入单价，元 / 千 token，用于成本核算';
COMMENT ON COLUMN t2sql.model_config.price_out IS '输出单价，元 / 千 token';
COMMENT ON COLUMN t2sql.model_config.secret_ref IS 'API Key 的 KMS 引用，为空表示内网无鉴权';
COMMENT ON COLUMN t2sql.model_config.status IS '状态：active 生效 / canary 灰度 / disabled 禁用';
COMMENT ON COLUMN t2sql.model_config.weight IS '灰度权重百分比，同能力多模型按此分流';

CREATE TABLE t2sql.query_log (
  id              bigserial PRIMARY KEY,
  trace_id        varchar(32)  NOT NULL,
  subject_id      varchar(64)  NOT NULL,
  datasource_id   bigint       NOT NULL REFERENCES t2sql.datasource (id),
  question        text         NOT NULL,
  sql_text        text,
  sql_fingerprint varchar(32),
  status          varchar(16)  NOT NULL,
  error_code      varchar(32),
  rows_returned   int,
  duration_ms     int,
  step_ms         jsonb,
  prompt_version  varchar(48),
  model_code      varchar(48),
  tokens_in       int,
  tokens_out      int,
  cost            numeric(10,6),
  policy_hash     varchar(16),
  created_at      timestamptz  NOT NULL DEFAULT now()
);
CREATE INDEX ix_query_log_subject ON t2sql.query_log (subject_id, created_at DESC);
CREATE INDEX ix_query_log_fp ON t2sql.query_log (sql_fingerprint);
CREATE INDEX ix_query_log_status ON t2sql.query_log (status, created_at DESC);

COMMENT ON TABLE  t2sql.query_log IS '问数记录：一次提问一行，含生成 SQL、耗时、成本与权限指纹';
COMMENT ON COLUMN t2sql.query_log.trace_id IS '链路 ID，与 Langfuse / Tempo 中的 trace 对应';
COMMENT ON COLUMN t2sql.query_log.subject_id IS '提问人主体 ID，来自认证中心，不存姓名与工号';
COMMENT ON COLUMN t2sql.query_log.question IS '用户原始问题（已按脱敏规则处理手机号、身份证等）';
COMMENT ON COLUMN t2sql.query_log.sql_text IS '最终执行的 SQL，仅内网留档，不对外导出';
COMMENT ON COLUMN t2sql.query_log.sql_fingerprint IS 'SQL 指纹：去字面量与空白后的哈希，用于同类问题聚合';
COMMENT ON COLUMN t2sql.query_log.status IS '结果：success / denied 越权 / failed 执行失败 / timeout 超时';
COMMENT ON COLUMN t2sql.query_log.error_code IS '失败原因码，如 TABLE_MISS、GUARD_BLOCK、DB_TIMEOUT';
COMMENT ON COLUMN t2sql.query_log.rows_returned IS '返回行数';
COMMENT ON COLUMN t2sql.query_log.duration_ms IS '端到端耗时毫秒';
COMMENT ON COLUMN t2sql.query_log.step_ms IS '各阶段耗时（decode、recall、generate、guard、execute）';
COMMENT ON COLUMN t2sql.query_log.prompt_version IS '使用的 Prompt 模板编码与版本，如 sql_generate@v12';
COMMENT ON COLUMN t2sql.query_log.model_code IS '使用的模型编码';
COMMENT ON COLUMN t2sql.query_log.tokens_in IS '输入 token 数';
COMMENT ON COLUMN t2sql.query_log.tokens_out IS '输出 token 数';
COMMENT ON COLUMN t2sql.query_log.cost IS '本次成本，元';
COMMENT ON COLUMN t2sql.query_log.policy_hash IS '授权策略指纹，用于回答「当时按哪套权限出的结果」';

CREATE TABLE t2sql.feedback (
  id            bigserial PRIMARY KEY,
  query_id      bigint      NOT NULL REFERENCES t2sql.query_log (id),
  type          varchar(16) NOT NULL,
  reason_code   varchar(32),
  comment       varchar(500),
  attributed_to varchar(32),
  created_by    varchar(64) NOT NULL,
  created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_feedback_query ON t2sql.feedback (query_id);

COMMENT ON TABLE  t2sql.feedback IS '结果反馈：点赞、点踩与纠错，badcase 闭环的入口';
COMMENT ON COLUMN t2sql.feedback.type IS '类型：useful 有用 / useless 无用 / wrong 结果错';
COMMENT ON COLUMN t2sql.feedback.reason_code IS '原因码：WRONG_METRIC 口径错 / WRONG_TABLE 选表错 / EMPTY 结果空 / NO_PERM 看不到数据';
COMMENT ON COLUMN t2sql.feedback.comment IS '用户补充说明';
COMMENT ON COLUMN t2sql.feedback.attributed_to IS '归因：semantic 语义层 / prompt / model / knowledge 术语样例';
COMMENT ON COLUMN t2sql.feedback.created_by IS '反馈人主体 ID';

CREATE TABLE t2sql.audit_outbox (
  id         bigserial PRIMARY KEY,
  event_id   varchar(40)  NOT NULL,
  payload    jsonb        NOT NULL,
  status     varchar(16)  NOT NULL DEFAULT 'pending',
  retry      smallint     NOT NULL DEFAULT 0,
  created_at timestamptz  NOT NULL DEFAULT now(),
  relayed_at timestamptz
);
CREATE UNIQUE INDEX ux_outbox_event ON t2sql.audit_outbox (event_id);
CREATE INDEX ix_outbox_pending ON t2sql.audit_outbox (created_at) WHERE status = 'pending';

COMMENT ON TABLE  t2sql.audit_outbox IS '平台侧审计 outbox：与业务变更同事务提交，relay 批量投递认证中心，保证审计不丢';
COMMENT ON COLUMN t2sql.audit_outbox.event_id IS '事件唯一 ID（UUIDv7），认证中心按此幂等去重';
COMMENT ON COLUMN t2sql.audit_outbox.payload IS '事件载荷，字段随事件类型变化，只放指纹不放完整 SQL 与结果集';
COMMENT ON COLUMN t2sql.audit_outbox.status IS '状态：pending 待投递 / sent 已投递 / dead 超过重试上限（需告警）';
COMMENT ON COLUMN t2sql.audit_outbox.retry IS '已重试次数，指数退避，最多 24 小时';
COMMENT ON COLUMN t2sql.audit_outbox.relayed_at IS '投递完成时间，空表示未投递';
"""


def upgrade() -> None:
    op.execute(PLATFORM_DDL)


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS t2sql CASCADE")
