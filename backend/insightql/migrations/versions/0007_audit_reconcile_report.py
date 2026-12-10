"""审计对账报表（P2-23）

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-11 11:00:00

对账结果要能举证：只在日志里打一行 WARNING，事后没人能说清「那天的差异是多少、
什么时候发现的、有没有冻结」。落一张报表表，按（自然日, 口径）唯一，重复跑只更新不大于原差异。

- `scope=daily`：每日全量对账（业务源 vs outbox，按 event 逐项）
- `scope=patrol`：5 分钟巡检的快照，只记积压/延迟，差异位恒为 0
- `frozen=true`：差异非 0 时冻结，页面与接口都以冻结值为准，不允许被后续重跑覆盖成 0
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = """
CREATE TABLE t2sql.audit_reconcile_report (
  id          bigserial    PRIMARY KEY,
  day         date         NOT NULL,
  scope       varchar(16)  NOT NULL,
  total_diff  int          NOT NULL DEFAULT 0,
  pending     int          NOT NULL DEFAULT 0,
  lag_seconds double precision NOT NULL DEFAULT 0,
  detail      jsonb        NOT NULL DEFAULT '{}'::jsonb,
  frozen      boolean      NOT NULL DEFAULT false,
  created_at  timestamptz  NOT NULL DEFAULT now(),
  updated_at  timestamptz  NOT NULL DEFAULT now(),
  CONSTRAINT uq_reconcile_day_scope UNIQUE (day, scope),
  CONSTRAINT ck_reconcile_scope CHECK (scope IN ('daily', 'patrol'))
);
CREATE INDEX ix_reconcile_day ON t2sql.audit_reconcile_report (day DESC, scope);

COMMENT ON TABLE  t2sql.audit_reconcile_report IS '审计对账报表：每日全量与 5 分钟巡检各一行，差异非 0 则冻结';
COMMENT ON COLUMN t2sql.audit_reconcile_report.day IS '对账自然日（Asia/Shanghai），巡检取当天';
COMMENT ON COLUMN t2sql.audit_reconcile_report.scope IS '对账口径：daily 全量 / patrol 巡检';
COMMENT ON COLUMN t2sql.audit_reconcile_report.total_diff IS '差异总条数：业务源应有数减 outbox 实有数';
COMMENT ON COLUMN t2sql.audit_reconcile_report.pending IS '快照时刻 outbox 待投递条数，巡检必填';
COMMENT ON COLUMN t2sql.audit_reconcile_report.lag_seconds IS '快照时刻最老待投递事件的积压秒数';
COMMENT ON COLUMN t2sql.audit_reconcile_report.detail IS '逐事件明细：expected / actual / diff，不含结果集与用户标识';
COMMENT ON COLUMN t2sql.audit_reconcile_report.frozen IS '是否冻结：差异非 0 置真，后续重跑不得把差异改小';
"""

DOWNGRADE = """
DROP TABLE IF EXISTS t2sql.audit_reconcile_report;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)