-- V4 · 平台审计事件接入：幂等去重表
-- 背景：平台 outbox relay 一直往 /api/v1/audit/events 投递，但认证中心没有对应入口，
-- 事件全部 401 后转 dead —— 审计链路上游通、下游断。本迁移补去重表，
-- 让「批量、异步、按 event_id 幂等」的契约有落地位置。
--
-- 为什么不给 audit_event 加唯一索引：它是按 ts 分区的表，PG 要求唯一索引必须含分区键，
-- 含 ts 的唯一索引挡不住「同一 event_id 落在不同分区」的重复投递。单独一张小表更干净。

CREATE TABLE uniauth.audit_ingest_seen (
  event_id    varchar(64) PRIMARY KEY,
  received_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ix_audit_ingest_seen_received ON uniauth.audit_ingest_seen (received_at);

COMMENT ON TABLE  uniauth.audit_ingest_seen IS '平台审计事件去重表：event_id 唯一，只增不改，用于幂等重投';
COMMENT ON COLUMN uniauth.audit_ingest_seen.event_id IS '平台 outbox 的 event_id（32 位十六进制），同一事件重投只入账一次';
COMMENT ON COLUMN uniauth.audit_ingest_seen.received_at IS '首次入账时间，用于按天清理与排障';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'uniauth_app') THEN
        EXECUTE 'GRANT SELECT, INSERT ON uniauth.audit_ingest_seen TO uniauth_app';
        EXECUTE 'REVOKE UPDATE, DELETE ON uniauth.audit_ingest_seen FROM uniauth_app';
    END IF;
END $$;