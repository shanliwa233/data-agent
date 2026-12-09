# 标准 SQL 规范（P0-09）

适用于 `docs/eval/` 下题库的 `gold_sql` 与 W4 的评测执行。目标是同一道题在 MySQL 8.0 与迁移后的 Doris 上语义一致、结果可复现、可自动比对。

## 1. 方言与对象

- P0 基准方言 MySQL 8.0；迁 Doris 时只改引擎与分区子句，SQL 语义不变。
- 只查 `dws_*`、`ads_*`、`dim_*` 中已授权的汇总层与维度层；`dwd_*` 默认不授权，题库不出现。
- 表名、字段名一律小写 `snake_case`；不使用 `SELECT *`。
- 表必须有别名（单表可省略），多表关联必须用别名限定字段。

## 2. 语句约束

1. 单语句，只有 `SELECT`；禁止 DDL、DML、存储过程、`INTO OUTFILE`。
2. 显式列出返回列；`expected_columns` 与 SELECT 列顺序一致，使用英文别名。
3. 每个查询必须带 `LIMIT`，且不超过 10000；榜单题按业务 Top N。
4. 聚合后再算比率：`SUM(x) / NULLIF(SUM(y), 0)`，不要先算行级比率再平均。
5. 除法统一 `NULLIF(分母, 0)`，避免除零；比率保留 4 位小数，金额保留 2 位。
6. 日期只按 `dt` 过滤；时间窗用 `CURRENT_DATE` 相对表达，评测运行时冻结系统时钟。
7. 不使用 `NOW()`、`RAND()`、`UUID()` 等非确定函数；场次时长需要当前时间时单独登记。
8. 字符串比较区分大小写按库默认；中文不做 trim、不做繁简转换。
9. `ORDER BY` 只用于榜单/趋势题；没有 `ORDER BY` 的结果按多重集合比对，不要求行序。
10. 不在 SQL 里写权限条件；`row_filter` 由平台在执行前注入，题库 SQL 保持业务语义。

## 3. 时间窗约定

| 表达 | 含义 |
| --- | --- |
| `DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY)` | 昨天（T-1），完整自然日 |
| `BETWEEN T-7 AND T-1` | 近 7 天，不含今天，共 7 个自然日 |
| `BETWEEN T-14 AND T-8` | 上一个 7 天，与近 7 天不重叠 |
| `DATE_FORMAT(CURRENT_DATE, '%Y-%m-01')` 至 T-1 | 本月至今，不含今天 |
| `hour_no BETWEEN 20 AND 22` | 20:00-22:59，含三个整点小时 |

- 数仓 `dt` 按 `Asia/Shanghai` 自然日分区；存储时间戳仍是 UTC，展示按上海时区。
- 评测运行前把数据库时钟与 `CURRENT_DATE` 固定到同一快照日，否则趋势题会漂移。

## 4. 结果比对

- 列名与顺序必须与 `expected_columns` 完全一致；多列、少列、改名都判错。
- 有 `ORDER BY` 的题按行序比对；无 `ORDER BY` 的题按行多重集合比对。
- 数值容差 `0.01`（金额/比率），字符串精确匹配，`NULL` 与 `0`、空串不等价。
- 结果为空时，若 gold 也为空判对；gold 非空而结果为空判 `empty`。
- 错误类型固定六类：`table_miss`、`column_miss`、`syntax`、`wrong_agg`、`wrong_filter`、`empty`；无错误为 `none`。

## 5. 题库维护

- 新增题必须填满 `question`、`gold_sql`、`tables`、`difficulty`、`metric`、`time_window`、`caliber_basis`、`expected_columns`。
- `difficulty`：1 单表直取；2 多表/聚合/比率；3 多表加口径、环比或小样本阈值。
- 每题至少两人评审：一人看 SQL 语义，一人看口径与权限；评审记录进 PR。
- 口径有疑问先登记 `caliber-questions.md`，不靠改 SQL 猜。
- 30 题是 P0 初版；W4 扩到 50 题并跑私有集，题目变更走版本号 `v0.2`。
