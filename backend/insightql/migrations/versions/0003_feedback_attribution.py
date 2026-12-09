"""feedback 增加归因规则列与「一人一提问一条有效反馈」唯一约束

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-09 20:10:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 归因规则码落库，Badcase 复盘时能直接按规则聚合，不用重算。
UPGRADE = """
ALTER TABLE t2sql.feedback
  ADD COLUMN IF NOT EXISTS attribution_rule varchar(32);

COMMENT ON COLUMN t2sql.feedback.attribution_rule IS
  '归因规则码：EMPTY_RESULT / TABLE_SELECTION / METRIC_CALIBER / ANSWER_PRESENTATION / EXECUTION_FAILED / PERMISSION_SCOPE / NO_ATTRIBUTION';

-- 同一提问同一人只保留一条有效反馈：改判走覆盖，撤销走 DELETE。
DELETE FROM t2sql.feedback a
 USING t2sql.feedback b
 WHERE a.query_id = b.query_id
   AND a.created_by = b.created_by
   AND a.id < b.id;

CREATE UNIQUE INDEX IF NOT EXISTS ux_feedback_subject_query
  ON t2sql.feedback (query_id, created_by);
"""

DOWNGRADE = """
DROP INDEX IF EXISTS t2sql.ux_feedback_subject_query;
ALTER TABLE t2sql.feedback DROP COLUMN IF EXISTS attribution_rule;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)