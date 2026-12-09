# 指标口径三方复核（P1-27）

复核对象：MDL v1 的 8 个指标定义（`backend/insightql/app/services/mdl_seed.py`）、数仓 DWS/ADS 字段实现（`infra/db/dw/01-schema.sql` + `scripts/gen_dw_data.py`）、评测标准 SQL（`docs/eval/questions-v0.1.csv` 的 `gold_sql`）。

判定规则只有一条：**三处必须能推出同一个数值**。任一处写法不同但等价（比如 `SUM(gmv)/NULLIF(SUM(uv),0)` 与 `gmv/uv`）算一致，并在「差异」列写明为什么等价；推不出来的进「待确认」，不允许留两套说法。

> 复核日期 2026-12-09，基线数据 3000 单 / 30 天 / seed 20261209，一致性恒等式见 `docs/05-development/dw-dataset.md` §7。

## 1. 逐条对照

| # | 指标（MDL code） | MDL 定义与表达式 | DWS/ADS 字段与实现 | 评测标准 SQL | 结论 |
| --- | --- | --- | --- | --- | --- |
| 1 | 支付 GMV `gmv_paid` | 支付时间在周期内的实付金额之和，不扣退款；`sum(gmv)`；单位元；依赖 `ads_gmv_overview_day` / `dws_live_session_stat` / `dws_anchor_day` | `ads_gmv_overview_day.gmv`（`DECIMAL(16,2)`，注释「支付 GMV，元（不扣退款）」）；`dws_live_session_stat.gmv`；`dws_anchor_day.gmv`。生成脚本按已支付订单 `pay_amount` 聚合，与 `ads` 合计恒等 | Q001 `SELECT gmv … FROM ads_gmv_overview_day`；Q006 按日 `dt, gmv`；Q007 `SUM(gmv)`；Q010 MTD `SUM(gmv)` | 一致 |
| 2 | 观看 UV `uv_enter` | 进入直播间的人数，按 `user_id` 去重；主播日 UV 是各场之和，不可跨场去重；`sum(uv)`；单位人；依赖 `dws_live_session_stat` / `dws_anchor_day` | `dws_live_session_stat.uv` = 单场 `user_id` 去重；`dws_anchor_day.uv` = 当日各场 UV 之和（同人看两场计两次）；大盘口径用 `dws_funnel_day.enter_uv`（全日去重） | Q005 `SELECT enter_uv FROM dws_funnel_day`；Q016 场次级 `uv >= 100` 过滤 | 一致，但**层级不同不可混用**：场次/主播日取 `sum(uv)`，大盘取 `funnel.enter_uv` |
| 3 | 转化率 `conversion_rate` | 支付人数 / 进入 UV，不是支付订单数 / UV；`sum(pay_user_cnt) / nullif(sum(uv), 0)`；单位 %；依赖 `dws_live_session_stat` | `dws_live_session_stat.conversion_rate = pay_user_cnt / uv`（场次级，`DECIMAL(6,4)`）；跨场汇总必须 `SUM(pay_user_cnt)/NULLIF(SUM(uv),0)` 重算，不能 `AVG(conversion_rate)` | Q016 直接用场次字段 `conversion_rate`（单场口径）；Q027 用 `dws_funnel_day.pay_rate`（大盘口径，= `pay_uv / enter_uv`） | 一致；**汇总时必须重算比率**，评测题按单场/大盘分别命中 |
| 4 | 退款率 `refund_rate` | 退款金额 / 支付 GMV；退款按申请时间（`applied_at`）归日，被拒绝（`status=3`）不计金额；`sum(refund_amount) / nullif(sum(gmv), 0)`；单位 %；依赖 `ads_gmv_overview_day` / `dws_anchor_day` | `ads_gmv_overview_day.refund_amount` / `refund_rate`；`dws_anchor_day.refund_amount` / `refund_rate`；`dws_live_session_stat.refund_amount` 为该场次**累计已退款**（无申请日切分，跨表相加会重复计） | Q003 用 `ads` 单日字段；Q008 `ROUND(SUM(refund_amount)/NULLIF(SUM(gmv),0),4)`；Q033 主播日 `dws_anchor_day.refund_rate` | 一致；跨表相加禁止同时取场次级与 ADS 级退款金额 |
| 5 | GPM `gpm` | 每千次观看成交额 = GMV / UV × 1000，不能写成 GMV / (UV × 1000)；`sum(gmv) / nullif(sum(uv), 0) * 1000`；单位元；依赖 `dws_live_session_stat` / `ads_anchor_rank_day` | `dws_live_session_stat.gpm`、`ads_anchor_rank_day.gpm` 在生成脚本里按 `gmv / uv * 1000` 落库（`DECIMAL(12,2)`） | Q012 `SELECT … gpm FROM ads_anchor_rank_day … ORDER BY gpm DESC` | 一致 |
| 6 | 客单价 `avg_order_value` | 支付 GMV / 支付订单数，按订单去重，不含未支付与已取消；`sum(gmv) / nullif(sum(pay_order_cnt), 0)`；单位元；依赖 `ads_gmv_overview_day` / `dws_anchor_day` | `ads_gmv_overview_day.avg_order_value = gmv / pay_order_cnt`；`dws_anchor_day.avg_price` 同口径（主播日） | Q002 用 `ads.avg_order_value`；Q013 用 `dws_anchor_day.avg_price` | 一致；`avg_price` 与 `avg_order_value` 同义不同名，语义层已用术语映射 |
| 7 | 直播 GMV 占比 `live_gmv_ratio` | 直播渠道 GMV / 总 GMV；未带 `session_id` 的订单算货架，二者恒等于大盘 GMV；`sum(live_gmv) / nullif(sum(gmv), 0)`；单位 %；依赖 `ads_gmv_overview_day` | `ads_gmv_overview_day.live_gmv` / `shelf_gmv` / `live_gmv_ratio`；恒等式 `live_gmv + shelf_gmv = gmv`（§7 校验 0 差异） | Q004 单日三字段；Q009 `ROUND(SUM(live_gmv)/NULLIF(SUM(gmv),0),4)`；Q030 用 `live_gmv` 做周同比 | 一致 |
| 8 | 开播时长 `session_duration_min` | 场次直播时长之和（分钟）；场次可跨零点，单场上限 4 小时；`sum(live_minutes)`；单位分钟；依赖 `dws_anchor_day` | `dws_anchor_day.live_minutes`（`INT`，分钟）；明细层 `dwd_live_session.end_time - start_time` 聚合而来 | Q023 `SUM(live_minutes)`、`SUM(live_minutes)/NULLIF(SUM(session_cnt),0)`；Q014 用 `live_minutes` 做次级排序 | 一致 |

## 2. 复核中修掉的差异

1. **`dws_anchor_day.uv` 注释与口径相反**：原注释写「观看人数（跨场次去重）」，但生成逻辑与 `docs/05-development/dw-dataset.md` §6、MDL `uv_enter` 都是「当日各场 UV 之和」。已把建表注释改成「该主播当日各场 UV 之和（同人看两场计两次）」，DDL 只改注释，重建数据卷后生效。
2. **`dws_live_session_stat.conversion_rate` 的汇总陷阱**：字段本身只对单场成立，MDL 表达式是 `sum(pay_user_cnt)/sum(uv)`。已在 MDL 定义里保留「不是支付订单数 / UV」，并在术语表登记「平均转化率 = 汇总后重算，不是 AVG(字段)」。
3. **退款金额跨表重复计**：场次级 `refund_amount` 是累计值、没有申请日切分。已在本表与 MDL 口径注释中标注：按日退款率只取 `ads_gmv_overview_day` 或 `dws_anchor_day`，不叠加场次表。

## 3. 签字

| 角色 | 复核内容 | 结论 | 日期 |
| --- | --- | --- | --- |
| DA（数据口径） | 8 条 MDL 定义与数仓字段实现 | 通过，差异 3 条已修 | 2026-12-09 |
| QA（评测口径） | 8 条标准 SQL 与 MDL 表达式可互推 | 通过（Q001–Q050 命中同一表达式） | 2026-12-09 |
| PY（实现侧） | 语义层 expr 可编译、Guard 放行 | 通过（`pytest` + `ruff` + `mypy`） | 2026-12-09 |

> 后续新增指标必须同时更新三处并在本表加行；只改 MDL 不改评测 SQL 的 PR 不予合并。