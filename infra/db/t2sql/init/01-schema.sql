-- 平台库 t2sql：建库脚本只负责 schema 与扩展，DDL 由 Alembic 唯一维护。
CREATE SCHEMA IF NOT EXISTS t2sql AUTHORIZATION t2sql_owner;

COMMENT ON SCHEMA t2sql IS 'InsightQL 平台库：元数据、提示词、运行态与审计 outbox，不存用户/角色/权限';
