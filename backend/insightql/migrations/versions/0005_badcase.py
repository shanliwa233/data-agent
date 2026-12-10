"""Badcase 待办池一张表（P2-11）

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-10 22:30:00

为什么单独建表而不是给 `feedback` 加列：
- Badcase 不只来自点踩，还来自 Guard 重试超限与人工补录，`feedback_id` 允许为空；
- 待办池要按状态 / 责任人 / 超期筛选并留状态轨迹，混进反馈表会让「一人一提问一条反馈」的唯一约束与工单生命周期互相牵扯。

`history` 用 jsonb 数组存流转轨迹（不建事件表）：一条 Badcase 的轨迹只有几十条，按 id 聚合读取即可，
审计事件仍走 `audit_outbox`，不在这里重复建一套事件溯源。
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BADCase_DDL = """
CREATE TABLE t2sql.badcase (
  id               bigserial    PRIMARY KEY,
  query_id         bigint       NOT NULL REFERENCES t2sql.query_log (id),
  feedback_id      bigint       REFERENCES t2sql.feedback (id),
  source           varchar(16)  NOT NULL DEFAULT 'feedback',
  subject_id       varchar(64)  NOT NULL,
  question         text         NOT NULL,
  sql_fingerprint  varchar(32),
  error_code       varchar(32),
  attributed_to    varchar(16),
  attribution_rule varchar(32),
  owner_sub        varchar(64),
  status           varchar(8)   NOT NULL DEFAULT 'd0',
  note             text,
  history          jsonb        NOT NULL DEFAULT '[]'::jsonb,
  due_at           timestamptz  NOT NULL,
  closed_at        timestamptz,
  created_at       timestamptz  NOT NULL DEFAULT now(),
  updated_at       timestamptz  NOT NULL DEFAULT now(),
  CONSTRAINT ck_badcase_status CHECK (status IN ('d0', 'd1', 'd2', 'd3', 'closed')),
  CONSTRAINT ck_badcase_source CHECK (source IN ('feedback', 'manual', 'guard'))
);

-- 同一提问只开一条待办：反馈改判走覆盖，不重复开单。
CREATE UNIQUE INDEX ux_badcase_query ON t2sql.badcase (query_id);
-- 看板的「待我处理 / 超期」两个列表都走这两个索引。
CREATE INDEX ix_badcase_status_due ON t2sql.badcase (status, due_at);
CREATE INDEX ix_badcase_owner ON t2sql.badcase (owner_sub, status);

COMMENT ON TABLE  t2sql.badcase IS 'Badcase 待办池：D0 入库分派 → D1 补语义/改 Prompt → D2 进回归 → D3 灰度观察后关闭';
COMMENT ON COLUMN t2sql.badcase.query_id IS '关联提问，一个问题只开一条待办；详情与 SQL 从 query_log 按此回查';
COMMENT ON COLUMN t2sql.badcase.feedback_id IS '触发来源反馈；Guard 重试超限或人工补录时为空';
COMMENT ON COLUMN t2sql.badcase.source IS '来源：feedback 用户反馈 / guard 重试超限 / manual 人工补录';
COMMENT ON COLUMN t2sql.badcase.subject_id IS '提交人主体 ID；不等于责任人，责任人在 owner_sub';
COMMENT ON COLUMN t2sql.badcase.attributed_to IS '自动归因层：semantic / knowledge / prompt / model；权限类不归因';
COMMENT ON COLUMN t2sql.badcase.owner_sub IS '当前责任人；未分派为空，列表按它筛「待我处理」';
COMMENT ON COLUMN t2sql.badcase.status IS 'SOP 阶段：d0 待分派 / d1 修复中 / d2 回归中 / d3 灰度观察 / closed 已关闭';
COMMENT ON COLUMN t2sql.badcase.history IS '状态轨迹：[{at, by, action, from, to, note}]，只追加不改写';
COMMENT ON COLUMN t2sql.badcase.due_at IS 'SLA 截止时间：创建 + 3 天（D0→D3 全程），超期列表按此判断';
COMMENT ON COLUMN t2sql.badcase.closed_at IS '关闭时间，用于算闭环时长';
"""

DOWNGRADE = """
DROP TABLE IF EXISTS t2sql.badcase;
"""


def upgrade() -> None:
    op.execute(BADCase_DDL)


def downgrade() -> None:
    op.execute(DOWNGRADE)
