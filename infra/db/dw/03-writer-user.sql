-- 数仓写入账号：只给 scripts/gen_dw_data.py 灌数用，平台业务不得使用。
-- 本地开发默认口令，生产不存在这个账号（生产由数据团队 ELT 写入）。
-- 用 mysql_native_password 是为了让本地 pymysql 不必额外装 cryptography，勿照搬到生产。

USE live_dw;

CREATE USER IF NOT EXISTS 'dw_writer'@'%' IDENTIFIED WITH mysql_native_password BY 'dev_live_dw_pwd';

GRANT ALL PRIVILEGES ON live_dw.* TO 'dw_writer'@'%';

FLUSH PRIVILEGES;