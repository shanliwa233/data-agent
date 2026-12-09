-- V3 · 收回审计分区的 UPDATE / DELETE
-- 背景：V2 用 GRANT ALL TABLES 粗放授权后只 REVOKE 了父表，
-- 分区子表（如 audit_event_2026_12）仍保留 UPDATE / DELETE，形成改审计的绕过路径。
-- 本迁移对父表、所有现有分区收回写权限，并把未来分区的默认权限一并收回。

DO $$
DECLARE
    partition_rel regclass;
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'uniauth_app') THEN
        EXECUTE 'REVOKE UPDATE, DELETE ON TABLE uniauth.audit_event FROM uniauth_app';

        FOR partition_rel IN
            SELECT child.oid::regclass
            FROM pg_class child
            JOIN pg_inherits inheritance ON inheritance.inhrelid = child.oid
            WHERE inheritance.inhparent = 'uniauth.audit_event'::regclass
        LOOP
            EXECUTE format('REVOKE UPDATE, DELETE ON TABLE %s FROM uniauth_app', partition_rel);
        END LOOP;

        -- 未来分区由 owner 创建时默认不带 UPDATE / DELETE；append-only 不依赖人工记得再 REVOKE。
        EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA uniauth REVOKE UPDATE, DELETE ON TABLES FROM uniauth_app';
    END IF;
END $$;
