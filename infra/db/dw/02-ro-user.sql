-- 数仓只读账号：Text2SQL 平台连库只允许用这个账号（docs/02 §12.4.7）
-- 只给维度层、汇总层、应用层授权；dwd_* 明细层不授权，后续按角色审批后单独开放。
-- 口令为本地开发默认值，生产必须走 KMS（kms://ds/live_dw_ro）。

USE live_dw;

CREATE USER IF NOT EXISTS 't2sql_ro'@'%' IDENTIFIED WITH mysql_native_password BY 'dev_live_dw_ro_pwd';

-- 维度层
GRANT SELECT ON live_dw.dim_date    TO 't2sql_ro'@'%';
GRANT SELECT ON live_dw.dim_user    TO 't2sql_ro'@'%';
GRANT SELECT ON live_dw.dim_anchor  TO 't2sql_ro'@'%';
GRANT SELECT ON live_dw.dim_room    TO 't2sql_ro'@'%';
GRANT SELECT ON live_dw.dim_product TO 't2sql_ro'@'%';
GRANT SELECT ON live_dw.dim_sku     TO 't2sql_ro'@'%';

-- 汇总层
GRANT SELECT ON live_dw.dws_live_session_stat TO 't2sql_ro'@'%';
GRANT SELECT ON live_dw.dws_anchor_day        TO 't2sql_ro'@'%';
GRANT SELECT ON live_dw.dws_product_day       TO 't2sql_ro'@'%';
GRANT SELECT ON live_dw.dws_room_hour         TO 't2sql_ro'@'%';
GRANT SELECT ON live_dw.dws_funnel_day        TO 't2sql_ro'@'%';

-- 应用层
GRANT SELECT ON live_dw.ads_gmv_overview_day   TO 't2sql_ro'@'%';
GRANT SELECT ON live_dw.ads_anchor_rank_day    TO 't2sql_ro'@'%';
GRANT SELECT ON live_dw.ads_category_rank_day  TO 't2sql_ro'@'%';

-- 明确不给写权限：只读账号不需要 INSERT/UPDATE/DELETE，也不给 SHOW DATABASES。
-- dim_user 本身只有脱敏字段（nickname_mask），原始昵称、手机号在建模阶段就不落库。

FLUSH PRIVILEGES;