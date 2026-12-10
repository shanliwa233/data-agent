"""看板补数据源、订阅补失败计数、新增导出任务表（P2-12 / P2-13）

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-11 10:00:00

`dashboard` 在 0004 里只存了 SQL，没有数据源：没有数据源就取不到 `data-scope`，
订阅无法按创建人权限执行。看板表此前为空，直接补 NOT NULL 列。
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = """
ALTER TABLE t2sql.dashboard
  ADD COLUMN datasource_id bigint NOT NULL REFERENCES t2sql.datasource (id);

COMMENT ON COLUMN t2sql.dashboard.datasource_id IS '卡片绑定的数据源：订阅执行时按创建人取该数据源的 data-scope';

ALTER TABLE t2sql.dashboard_subscription
  ADD COLUMN fail_count smallint NOT NULL DEFAULT 0,
  ADD COLUMN last_status varchar(16),
  ADD COLUMN last_error varchar(255);

COMMENT ON COLUMN t2sql.dashboard_subscription.fail_count IS '连续失败次数：成功清零，达到 3 次置 dead 并通知创建人';
COMMENT ON COLUMN t2sql.dashboard_subscription.last_status IS '最近一次执行结果：success / failed / dead';
COMMENT ON COLUMN t2sql.dashboard_subscription.last_error IS '最近一次失败摘要，只放错误码与人话，不放结果集';

CREATE TABLE t2sql.export_job (
  id             bigserial    PRIMARY KEY,
  query_id       bigint       NOT NULL REFERENCES t2sql.query_log (id),
  subject_id     varchar(64)  NOT NULL,
  format         varchar(8)   NOT NULL DEFAULT 'csv',
  status         varchar(16)  NOT NULL DEFAULT 'queued',
  row_limit      int          NOT NULL DEFAULT 100000,
  rows_exported  int,
  object_key     varchar(255),
  masked_columns jsonb        NOT NULL DEFAULT '[]'::jsonb,
  error_code     varchar(32),
  error_message  varchar(255),
  expires_at     timestamptz,
  created_at     timestamptz  NOT NULL DEFAULT now(),
  finished_at    timestamptz,
  CONSTRAINT ck_export_status CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'expired')),
  CONSTRAINT ck_export_format CHECK (format IN ('csv', 'xlsx'))
);
CREATE INDEX ix_export_subject ON t2sql.export_job (subject_id, created_at DESC);
CREATE INDEX ix_export_status ON t2sql.export_job (status, created_at);

COMMENT ON TABLE  t2sql.export_job IS '导出任务：重跑原 SQL 生成文件，7 天后过期；下载走短时签名 URL';
COMMENT ON COLUMN t2sql.export_job.query_id IS '来源提问；导出重跑 query_log.sql_text，不缓存结果集';
COMMENT ON COLUMN t2sql.export_job.subject_id IS '发起人主体 ID，只有本人能查任务与下载';
COMMENT ON COLUMN t2sql.export_job.row_limit IS '导出硬上限，默认 10 万行；超过截断并在结果里标注';
COMMENT ON COLUMN t2sql.export_job.object_key IS '对象存储键，如 exports/sub_10001/12.csv';
COMMENT ON COLUMN t2sql.export_job.masked_columns IS '本次导出实际脱敏的列名，供审计与页面提示';
COMMENT ON COLUMN t2sql.export_job.expires_at IS '文件过期时间：生成后 7 天，过期后任务置 expired';
"""

DOWNGRADE = """
DROP TABLE IF EXISTS t2sql.export_job;
ALTER TABLE t2sql.dashboard_subscription
  DROP COLUMN IF EXISTS fail_count,
  DROP COLUMN IF EXISTS last_status,
  DROP COLUMN IF EXISTS last_error;
ALTER TABLE t2sql.dashboard DROP COLUMN IF EXISTS datasource_id;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
