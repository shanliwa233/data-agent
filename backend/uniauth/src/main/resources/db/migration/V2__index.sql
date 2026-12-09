-- V2 · 审计索引 + 应用账号授权 + 审计表只追加
-- 索引口径见 docs/02 §12.3.5（C-05：subject / object / event，不是 subject_id / resource / action）。

CREATE INDEX ix_audit_subject ON uniauth.audit_event (subject, ts DESC);
CREATE INDEX ix_audit_object ON uniauth.audit_event (object, ts DESC);
CREATE INDEX ix_audit_event ON uniauth.audit_event (event, ts DESC);
CREATE INDEX ix_audit_trace ON uniauth.audit_event (trace_id);

-- 应用账号只能 INSERT / SELECT 审计事件：REVOKE 是「审计不可改」的数据库级兜底。
-- 角色由 infra/db/uniauth/init/01-schema-and-roles.sql 创建；不存在时跳过，便于独立部署沿用自有角色。
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'uniauth_app') THEN
        EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA uniauth TO uniauth_app';
        EXECUTE 'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA uniauth TO uniauth_app';
        EXECUTE 'REVOKE UPDATE, DELETE ON uniauth.audit_event FROM uniauth_app';
    END IF;
END $$;
