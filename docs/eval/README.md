# P0-09 出题与标注

目标不是「凑 50 道 SQL」，而是用 30 道可复跑的问题把指标口径、表选择和 SQL 写法钉住，W4 再扩到 50 题并跑私有集。

## 文件

| 文件 | 用途 |
| --- | --- |
| `question-bank-template.csv` | 50 题模板，`Q001`–`Q050`，字段与 `eval_case` 对齐，默认 `enabled=false` |
| `questions-v0.1.csv` | 50 题，覆盖 §12.4.2 八指标与常用维度/场次/商品/漏斗/环比 |
| `w6-recall-set.csv` | W6 召回评测 100 题：复用上述 50 题（派生列已剔除）+ 50 道维度/指标题，含 3 道值命中题 |
| `w6-recall-baseline.json` / `.md` | W6 召回基线：选表/选列/值命中、置信度、延迟与未命中归因 |
| `sql-standard.md` | 方言、只读、LIMIT、日期窗、结果比对、维护流程 |
| `caliber-questions.md` | 15 条口径疑问，已裁定的写结论，未裁定的标「待确认」 |

## 字段

`id,dataset,question,gold_sql,tables,difficulty,metric,time_window,caliber_basis,expected_columns,notes,enabled`

- `difficulty`：1 单表直取；2 多表/聚合/比率；3 多表加口径、环比或小样本阈值。
- `gold_sql`：单条只读 SQL，按 `sql-standard.md`；`tables` 用逗号列全，供召回与权限预检。
- `expected_columns`：与 SELECT 顺序一致，结果比对按此校验列名与顺序。
- `enabled`：模板默认 `false`，评审通过后改 `true`；未填完的题不得进评测。

## 30 题覆盖

- 大盘：Q001–Q010（GMV、客单价、退款率、直播占比、7 日、月累计）。
- 主播/场次：Q011–Q018（榜单、GPM、客单价、场次 GMV、转化率、峰值、停留）。
- 类目/商品/时段：Q019–Q025（类目榜、退款异常、商品榜、点击转化、小时段）。
- 漏斗/环比：Q026–Q030（六层漏斗、7 日转化、类目退款金额、7 日环比、周同比）。

难度分布：1 档 12 题、2 档 14 题、3 档 4 题。

## 召回评测字段

`w6-recall-set.csv` 用另一套字段，不执行 SQL：

`id,question,expected_tables,expected_columns,expected_value,difficulty,scene,notes`

- `expected_tables`：gold SQL 涉及的全部表，逗号分隔；表命中要求全部出现。
- `expected_columns`：只保留数仓真实列，派生别名（`total_gmv`、`growth_rate` 等）已剔除。
- `expected_value`：仅口语值题填写（如「华东」→ `region`、「达人」→ `room_type='talent'`）。
- 运行：`python scripts/dev/w6-recall-eval.py`，默认写 `w6-recall-baseline.{json,md}`。

## 已知限制

- 没有真实 DWS/ADS 数据源与只读账号（W0 第 4 项未就绪），30 题只做了结构与口径校验，未执行比对；W4 才跑真实结果。
- `ads_anchor_rank_day` 只产 Top 20，题库只取 Top 10；超过 20 的题不进入 P0。
- `dws_live_session_stat.conversion_rate` 与 `dws_funnel_day.pay_rate` 的分母可能不一致，见 `caliber-questions.md` C-04；W4 前必须确认。
- 题库使用 `CURRENT_DATE` 相对日期；评测运行时固定时钟，否则趋势题会漂移。
