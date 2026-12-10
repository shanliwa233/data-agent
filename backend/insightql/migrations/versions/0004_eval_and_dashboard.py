"""评测中心与看板订阅六张表（P2-01）

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-10 20:00:00

字段与 COMMENT 照 docs/02 §12.2.6 / §12.2.7；在文档基础上补 W9 必需的可比较字段：
- `eval_case.case_no` / `metric` / `expected_columns`：固定样本与分层抽样的依据；
- `eval_run.sample_size` / `sample_fingerprint` / `mode` / `baseline_run_id`：
  阶段 30 题冒烟与全量验收必须能区分，且同一版本的两次批次可算差值（P2 计划 §3.5）。
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EVAL_DDL = """
CREATE TABLE t2sql.eval_dataset (
  id            bigserial PRIMARY KEY,
  name          varchar(64)  NOT NULL,
  version       varchar(16)  NOT NULL DEFAULT 'v1',
  datasource_id bigint       NOT NULL REFERENCES t2sql.datasource (id),
  kind          varchar(16)  NOT NULL,
  description   varchar(255),
  sample_size   int          NOT NULL DEFAULT 30,
  sample_case_nos text[]     NOT NULL DEFAULT '{}',
  created_by    varchar(64)  NOT NULL DEFAULT 'system',
  created_at    timestamptz  NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_eval_dataset ON t2sql.eval_dataset (name, version);
CREATE INDEX ix_eval_dataset_kind ON t2sql.eval_dataset (kind, created_at DESC);

COMMENT ON TABLE  t2sql.eval_dataset IS '评测集：私有集、公开集与权限回归集；版本化，不覆写历史';
COMMENT ON COLUMN t2sql.eval_dataset.name IS '评测集名称，如 电商私有集';
COMMENT ON COLUMN t2sql.eval_dataset.version IS '评测集版本，如 v1.1；扩集新建版本，旧版本保留供历史批次对照';
COMMENT ON COLUMN t2sql.eval_dataset.kind IS '类型：private 私有 / bird / spider 公开基准 / permission 权限回归';
COMMENT ON COLUMN t2sql.eval_dataset.description IS '用途说明与维护人';
COMMENT ON COLUMN t2sql.eval_dataset.sample_size IS '阶段冒烟固定题量，默认 30；全量模式忽略此值';
COMMENT ON COLUMN t2sql.eval_dataset.sample_case_nos IS '固化冒烟样本的 case_no 列表，首次生成后不再随机重抽';

CREATE TABLE t2sql.eval_case (
  id               bigserial PRIMARY KEY,
  dataset_id       bigint       NOT NULL REFERENCES t2sql.eval_dataset (id),
  case_no          varchar(16)  NOT NULL,
  question         text         NOT NULL,
  gold_sql         text         NOT NULL,
  tables           text[]       NOT NULL DEFAULT '{}',
  metric           varchar(32),
  difficulty       smallint     NOT NULL DEFAULT 1,
  expected_columns text[]       NOT NULL DEFAULT '{}',
  enabled          boolean      NOT NULL DEFAULT true,
  created_at       timestamptz  NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_eval_case ON t2sql.eval_case (dataset_id, case_no);
CREATE INDEX ix_eval_case_ds ON t2sql.eval_case (dataset_id, enabled);
CREATE INDEX ix_eval_case_metric ON t2sql.eval_case (dataset_id, metric);

COMMENT ON TABLE  t2sql.eval_case IS '评测用例：问句与标准答案 SQL';
COMMENT ON COLUMN t2sql.eval_case.case_no IS '题号，如 Q001；同一评测集内唯一，样本指纹按此计算';
COMMENT ON COLUMN t2sql.eval_case.question IS '问句原文';
COMMENT ON COLUMN t2sql.eval_case.gold_sql IS '标准 SQL，执行结果用作对比基准';
COMMENT ON COLUMN t2sql.eval_case.tables IS '涉及表名数组，用于分层抽样覆盖面校验';
COMMENT ON COLUMN t2sql.eval_case.metric IS '主指标中文名，如 支付 GMV；用于 8 指标分层覆盖';
COMMENT ON COLUMN t2sql.eval_case.difficulty IS '难度：1 单表 / 2 多表 / 3 多表加口径';
COMMENT ON COLUMN t2sql.eval_case.expected_columns IS '期望输出列，列名归一与投影比较用；为空时回退 gold 结果列名';
COMMENT ON COLUMN t2sql.eval_case.enabled IS '是否参与评测';

CREATE TABLE t2sql.eval_run (
  id                 bigserial PRIMARY KEY,
  dataset_id         bigint       NOT NULL REFERENCES t2sql.eval_dataset (id),
  model_code         varchar(48)  NOT NULL,
  prompt_version     varchar(48)  NOT NULL,
  mode               varchar(16)  NOT NULL DEFAULT 'smoke',
  sample_size        int          NOT NULL DEFAULT 0,
  sample_fingerprint varchar(32),
  baseline_run_id    bigint       REFERENCES t2sql.eval_run (id),
  status             varchar(16)  NOT NULL DEFAULT 'running',
  total              int          NOT NULL DEFAULT 0,
  passed             int          NOT NULL DEFAULT 0,
  ex_rate            numeric(5,2),
  p95_ms             int,
  triggered_by       varchar(64)  NOT NULL,
  error_message      varchar(255),
  started_at         timestamptz  NOT NULL DEFAULT now(),
  finished_at        timestamptz
);
CREATE INDEX ix_eval_run_ds ON t2sql.eval_run (dataset_id, started_at DESC);
CREATE INDEX ix_eval_run_status ON t2sql.eval_run (status, started_at DESC);

COMMENT ON TABLE  t2sql.eval_run IS '评测批次：一次「模型 × Prompt 版本 × 数据集」的执行';
COMMENT ON COLUMN t2sql.eval_run.model_code IS '被测模型编码';
COMMENT ON COLUMN t2sql.eval_run.prompt_version IS '被测 Prompt 版本，如 sql_generate@v12';
COMMENT ON COLUMN t2sql.eval_run.mode IS '模式：smoke 固定样本冒烟 / full 全量验收';
COMMENT ON COLUMN t2sql.eval_run.sample_size IS '本批次实际题量';
COMMENT ON COLUMN t2sql.eval_run.sample_fingerprint IS '样本指纹：题号集合规范化后 sha256 前 8 位，用于判定两批是否可比';
COMMENT ON COLUMN t2sql.eval_run.baseline_run_id IS '对比基线批次；为差值计算的上游，不覆盖历史批次';
COMMENT ON COLUMN t2sql.eval_run.status IS '状态：running / finished / failed';
COMMENT ON COLUMN t2sql.eval_run.total IS '用例总数';
COMMENT ON COLUMN t2sql.eval_run.passed IS '通过数（执行结果与标准答案一致）';
COMMENT ON COLUMN t2sql.eval_run.ex_rate IS '执行准确率 EX，百分比';
COMMENT ON COLUMN t2sql.eval_run.p95_ms IS '本批次 P95 耗时毫秒';
COMMENT ON COLUMN t2sql.eval_run.triggered_by IS '触发人主体 ID';
COMMENT ON COLUMN t2sql.eval_run.error_message IS '批次级失败原因，逐题原因在 eval_case_result';
COMMENT ON COLUMN t2sql.eval_run.finished_at IS '结束时间，空表示进行中';

CREATE TABLE t2sql.eval_case_result (
  id              bigserial PRIMARY KEY,
  run_id          bigint      NOT NULL REFERENCES t2sql.eval_run (id),
  case_id         bigint      NOT NULL REFERENCES t2sql.eval_case (id),
  passed          boolean     NOT NULL,
  pred_sql        text,
  error_type      varchar(24),
  column_mismatch boolean     NOT NULL DEFAULT false,
  expected_rows   int,
  actual_rows     int,
  duration_ms     int,
  error_message   varchar(255)
);
CREATE INDEX ix_case_result_run ON t2sql.eval_case_result (run_id, passed);
CREATE INDEX ix_case_result_case ON t2sql.eval_case_result (case_id);

COMMENT ON TABLE  t2sql.eval_case_result IS '评测明细：一个批次里每个用例的结果，badcase 归因的原始数据';
COMMENT ON COLUMN t2sql.eval_case_result.passed IS '是否与标准结果一致';
COMMENT ON COLUMN t2sql.eval_case_result.pred_sql IS '模型生成的 SQL，供页面下钻';
COMMENT ON COLUMN t2sql.eval_case_result.error_type IS '错误类型：none / table_miss / column_miss / syntax / wrong_agg / wrong_filter / empty / pipeline';
COMMENT ON COLUMN t2sql.eval_case_result.column_mismatch IS '列名不一致但行集一致时为 true，不判失败，仅提示别名差异';
COMMENT ON COLUMN t2sql.eval_case_result.expected_rows IS '标准结果行数';
COMMENT ON COLUMN t2sql.eval_case_result.actual_rows IS '模型结果行数';
COMMENT ON COLUMN t2sql.eval_case_result.duration_ms IS '该用例耗时毫秒';
COMMENT ON COLUMN t2sql.eval_case_result.error_message IS '失败摘要，只放原因码与行列数，不放结果单元格值';

CREATE TABLE t2sql.dashboard (
  id           bigserial PRIMARY KEY,
  name         varchar(64) NOT NULL,
  question     text,
  sql_text     text        NOT NULL,
  chart_type   varchar(16) NOT NULL,
  chart_config jsonb,
  owner_id     varchar(64) NOT NULL,
  visibility   varchar(16) NOT NULL DEFAULT 'private',
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_dashboard_owner ON t2sql.dashboard (owner_id, updated_at DESC);

COMMENT ON TABLE  t2sql.dashboard IS '看板卡片：由一次问数固化而来，SQL 与图表配置一并保存';
COMMENT ON COLUMN t2sql.dashboard.name IS '卡片标题';
COMMENT ON COLUMN t2sql.dashboard.question IS '原始问句，用于回溯这张卡片的来历';
COMMENT ON COLUMN t2sql.dashboard.sql_text IS '固化的 SQL，带占位符 ${日期} 供订阅时替换';
COMMENT ON COLUMN t2sql.dashboard.chart_type IS '图表类型：line / bar / pie / table / kpi';
COMMENT ON COLUMN t2sql.dashboard.chart_config IS '图表配置（轴、颜色、数值格式）';
COMMENT ON COLUMN t2sql.dashboard.owner_id IS '创建人主体 ID';
COMMENT ON COLUMN t2sql.dashboard.visibility IS '可见性：private 仅自己 / org 本部门 / public 全公司';

CREATE TABLE t2sql.dashboard_subscription (
  id           bigserial PRIMARY KEY,
  dashboard_id bigint       NOT NULL REFERENCES t2sql.dashboard (id),
  channel      varchar(16)  NOT NULL,
  target       varchar(255) NOT NULL,
  cron         varchar(32)  NOT NULL,
  enabled      boolean      NOT NULL DEFAULT true,
  last_run_at  timestamptz,
  next_run_at  timestamptz,
  created_by   varchar(64)  NOT NULL
);
CREATE INDEX ix_sub_next ON t2sql.dashboard_subscription (next_run_at) WHERE enabled;

COMMENT ON TABLE  t2sql.dashboard_subscription IS '看板订阅：定时把卡片结果推到群或个人';
COMMENT ON COLUMN t2sql.dashboard_subscription.channel IS '通道：feishu / wecom / email / miniapp';
COMMENT ON COLUMN t2sql.dashboard_subscription.target IS '目标：群 ID、邮箱或用户主体 ID';
COMMENT ON COLUMN t2sql.dashboard_subscription.cron IS '调度表达式，如 0 9 * * 1';
COMMENT ON COLUMN t2sql.dashboard_subscription.enabled IS '是否启用';
COMMENT ON COLUMN t2sql.dashboard_subscription.last_run_at IS '最近一次推送时间';
COMMENT ON COLUMN t2sql.dashboard_subscription.next_run_at IS '下次推送时间，由调度器回填';
COMMENT ON COLUMN t2sql.dashboard_subscription.created_by IS '订阅创建人主体 ID（推送时按其权限执行）';
"""


def upgrade() -> None:
    op.execute(EVAL_DDL)


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS t2sql.dashboard_subscription;
        DROP TABLE IF EXISTS t2sql.dashboard;
        DROP TABLE IF EXISTS t2sql.eval_case_result;
        DROP TABLE IF EXISTS t2sql.eval_run;
        DROP TABLE IF EXISTS t2sql.eval_case;
        DROP TABLE IF EXISTS t2sql.eval_dataset;
        """
    )
