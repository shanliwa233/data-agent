# W6 召回基线报告

- 模式：`local-hash`（embedding 为本地哈希向量（local-hash），结论仅代表降级链路；bge-m3 需配置 EMBEDDING_BASE_URL 后重跑）
- 题目：100；索引：14 表 / 134 列 / 60 术语 / 0 样例 / 215 值
- 选表命中率：**100.0%**（100/100）；平均表精确率 37.4%，平均召回 4.28 张表
- 选列命中率：**85.0%**（85/100）
- 值命中率：100.0%（3/3）
- 平均置信度：0.698；澄清 3 题；二次召回 3 题
- 延迟：P50 18ms / P95 20ms

## 未命中题

- `W6-011` 昨天支付 GMV 最高的 10 位主播是谁？ → 缺表 无；缺列 ['rank_no']；召回 ['dws_anchor_day', 'dws_live_session_stat', 'ads_gmv_overview_day', 'dim_anchor', 'ads_anchor_rank_day', 'dim_room']
- `W6-012` 昨天 GPM 最高的 5 位主播是谁？ → 缺表 无；缺列 ['gmv']；召回 ['ads_anchor_rank_day', 'dws_live_session_stat', 'dim_anchor', 'dim_room', 'dws_anchor_day']
- `W6-013` 昨天客单价最高的 5 位主播是谁？ → 缺表 无；缺列 ['gmv']；召回 ['dws_anchor_day', 'ads_gmv_overview_day', 'dim_anchor', 'ads_anchor_rank_day', 'dim_room', 'dws_live_session_stat']
- `W6-015` 昨天支付 GMV 最高的 5 个直播场次是哪些？ → 缺表 无；缺列 ['anchor_name']；召回 ['dws_live_session_stat', 'dws_anchor_day', 'ads_gmv_overview_day', 'dim_anchor', 'dim_room']
- `W6-016` 昨天 UV 不少于 100 的场次中，转化率最低的 5 场是哪些？ → 缺表 无；缺列 ['session_id']；召回 ['dws_live_session_stat', 'dws_anchor_day', 'dim_anchor', 'dim_room']
- `W6-019` 昨天支付 GMV 最高的 10 个一级类目是哪些？ → 缺表 无；缺列 ['rank_no']；召回 ['dim_product', 'ads_category_rank_day', 'dws_live_session_stat', 'ads_gmv_overview_day', 'dws_anchor_day', 'dws_product_day', 'dim_anchor', 'dim_room']
- `W6-026` 昨天直播漏斗各层人数、进入率和支付转化率是多少？ → 缺表 无；缺列 ['add_cart_uv', 'order_uv']；召回 ['dws_funnel_day', 'dws_live_session_stat', 'dim_anchor', 'dim_room']
- `W6-035` 昨天峰值同时在线最高的 5 位主播是谁？ → 缺表 无；缺列 ['gmv']；召回 ['dim_anchor', 'dws_anchor_day', 'dws_live_session_stat', 'ads_anchor_rank_day', 'dim_room']
- `W6-037` 昨天加购件数最多的 5 个场次是哪些？ → 缺表 无；缺列 ['gmv']；召回 ['dws_live_session_stat', 'dim_anchor', 'dim_room']
- `W6-039` 昨天退款金额最高的 5 个场次是哪些？ → 缺表 无；缺列 ['anchor_name']；召回 ['ads_gmv_overview_day', 'dws_live_session_stat', 'dws_anchor_day', 'dim_anchor', 'dim_room']
- `W6-040` 昨天下单与支付差距最大的 5 个场次是哪些？ → 缺表 无；缺列 ['order_cnt']；召回 ['dws_live_session_stat', 'dim_anchor', 'dim_room']
- `W6-041` 昨天加购件数最多的 10 个商品是哪些？ → 缺表 无；缺列 ['gmv']；召回 ['dws_live_session_stat', 'dim_product', 'dws_product_day', 'dim_anchor', 'dim_room']
- `W6-071` 昨天观看人数最多的 10 个场次是哪些？ → 缺表 无；缺列 ['session_id']；召回 ['dws_live_session_stat', 'dws_anchor_day', 'dim_anchor', 'dim_room']
- `W6-077` 昨天支付订单数最多的 10 个场次是哪些？ → 缺表 无；缺列 ['session_id']；召回 ['dws_live_session_stat', 'ads_gmv_overview_day', 'dim_anchor', 'dim_room']
- `W6-091` 昨天 21 点各直播间的 GMV 是多少？ → 缺表 无；缺列 ['hour_no']；召回 ['dim_room', 'ads_gmv_overview_day', 'dws_live_session_stat', 'dws_anchor_day', 'dim_anchor', 'dws_room_hour']
