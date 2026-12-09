-- 认证库 uniauth 建库脚本（仅本地/首建）：schema + 应用账号。
-- 迁移账号 uniauth_owner 由 POSTGRES_USER 指定；应用账号 uniauth_app 只拿到业务权限。
CREATE SCHEMA IF NOT EXISTS uniauth AUTHORIZATION uniauth_owner;

COMMENT ON SCHEMA uniauth IS '统一身份认证库：应用、权限点、组织、用户、角色、策略、会话与审计';

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'uniauth_app') THEN
    CREATE ROLE uniauth_app LOGIN PASSWORD 'dev_uniauth_app_pwd' NOSUPERUSER NOCREATEDB NOCREATEROLE;
  END IF;
END $$;

GRANT CONNECT ON DATABASE uniauth TO uniauth_app;
GRANT USAGE ON SCHEMA uniauth TO uniauth_app;
