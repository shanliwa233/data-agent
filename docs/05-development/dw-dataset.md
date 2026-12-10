# 直播电商数仓（P0 首个可同步源库）

P0 的 W2 需要「一个能同步 Schema、能跑通问数的源库」。外部客户数据源进不来，这里自带一套可复现的直播电商数仓：表结构照 `docs/02-功能详细设计.md` §12.4 实现，指标口径照 §12.4.2，数据由脚本按指定条数生成。**它不是 mock 接口，是真的 MySQL 8.0 实例**，平台侧按普通 MySQL 数据源接入即可。

## 1. 起停与连接

| 项 | 值 |
| --- | --- |
| compose 服务 | `mysql-dw`（`mysql:8.0`） |
| 容器名 | `insightql-mysql-dw` |
| 宿主端口 | **3307**（避免和本机 3306 冲突） |
| 库名 | `live_dw` |
| 字符集 / 时区 | `utf8mb4` / `+08:00` |
| 初始化脚本 | `infra/db/dw/01-schema.sql`（建库建表）、`02-ro-user.sql`（只读账号）、`03-writer-user.sql`（灌数账号） |

```bash
docker compose up -d --wait mysql-dw     # 或 make dw-up
make dw-data                             # 灌数，默认 3000 单 / 30 天
make dw-data ARGS="--reset --orders 6000 --days 45"
```

Windows 无 make：`pwsh scripts/dev/tasks.ps1 dw-data "--reset --orders 6000"`。

> 初始化脚本只在**数据卷为空**时执行。改完 `infra/db/dw/*.sql` 要重来一遍：`docker compose down -v && docker compose up -d --wait mysql-dw`。

## 2. 账号与权限

| 账号 | 口令 | 权限 | 用途 |
| --- | --- | --- | --- |
| `root` | `dev_live_dw_root_pwd` | 全库 | 本地调试、口径校验（要读 dwd） |
| `t2sql_ro` | `dev_live_dw_ro_pwd` | 6 dim + 5 dws + 3 ads 共 14 张表 `SELECT` | **平台接入用这个**，dwd 明细不可见 |
| `dw_writer` | `dev_live_dw_pwd` | `live_dw.*` 全部 | 只给生成脚本用，不配进平台 |

只读账号看不到 dwd 是设计如此：明细层是数据团队的加工区，问数只面向 dimensional 层。这条同时是个天然的权限演练——平台同步出来的表如果是 14 张，说明连的是 `t2sql_ro` 而不是 root。

## 3. KMS 约定

本地没有 KMS，`secret_ref` 用环境变量替身，接口里仍然只有引用：

```
kms://ds/live_dw_ro  →  .env 的 KMS_DS_LIVE_DW_RO
```

`.env.example` 已加 `DW_*` 与 `KMS_DS_LIVE_DW_RO` 两组变量。生产切真 KMS 时只换 provider 实现，数据源表里的 `secret_ref` 不动（红线 7）。

## 4. 表清单（21 张）

| 层 | 表 | 说明 |
| --- | --- | --- |
| DIM | `dim_date` | 日期维，30 行，覆盖生成区间 |
| DIM | `dim_user` | 用户维，6000 行（默认，含 `region` 大区列供行级权限过滤） |
| DIM | `dim_anchor` | 主播维，20 行 |
| DIM | `dim_room` | 直播间维，26 行（含所属主播、平台、类目偏好） |
| DIM | `dim_product` | 商品维，120 行（L1/L2 类目、品牌、店铺） |
| DIM | `dim_sku` | SKU 维，241 行 |
| DWD | `dwd_order` | 订单主表，3000 行（支付/未支付/取消） |
| DWD | `dwd_order_item` | 订单明细，4410 行 |
| DWD | `dwd_pay_flow` | 支付流水，2584 行 |
| DWD | `dwd_refund` | 退款单，234 行（含已拒绝） |
| DWD | `dwd_live_session` | 直播场次，581 行 |
| DWD | `dwd_live_view_log` | 观看日志，542648 行（最大表） |
| DWD | `dwd_live_interact` | 互动日志（点赞/评论/加购），85574 行 |
| DWS | `dws_live_session_stat` | 场次级汇总，581 行 |
| DWS | `dws_anchor_day` | 主播日汇总，430 行 |
| DWS | `dws_product_day` | 商品日汇总，2124 行 |
| DWS | `dws_room_hour` | 直播间小时级流量，1938 行 |
| DWS | `dws_funnel_day` | 全站日漏斗，30 行 |
| ADS | `ads_gmv_overview_day` | 大盘日汇总，120 行（按买家大区分行） |
| ADS | `ads_anchor_rank_day` | 主播日榜，396 行（按大区分榜） |
| ADS | `ads_category_rank_day` | 类目日榜，449 行 |

合计 651,532 行（默认 3000 单 / 30 天 / seed 20261209，2026-12-10 重新生成）。所有表和列都带中文 `COMMENT`，`check_ddl_comments` 对平台库生效、对数仓不强制，但同步进语义模型时注释就是召回的主要线索，不能省。

> **区域维度（R-01）**：`dim_anchor.region` 存主播所属大区；`dws_live_session_stat`、`dws_anchor_day`、`dws_room_hour` 冗余该列，`ads_anchor_rank_day` 按大区分榜；`ads_gmv_overview_day.region` 是买家所属大区。这样 `region IN ('华东')` 的行级策略在主播、场次、直播间小时和大盘指标上都有列可落，不再 fail-closed。

`ads_category_rank_day.category_l2` 声明为 `NOT NULL DEFAULT ''`（它参与主键，MySQL 会隐式改非空，干脆显式写上），主键 `(dt, category_l1, category_l2)`，`rank_no` 另建 `ix_rank_category (dt, rank_no)`。

## 5. 生成脚本

`scripts/gen_dw_data.py`：只造 DWD 明细，DWS/ADS 全部由明细聚合，所以任何口径都能顺着明细回查。

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--orders` | 3000 | 订单条数，最直观的"数据量"旋钮 |
| `--days` | 30 | 覆盖天数，`< 15` 会警告（Q029/Q030 需要近 7 天 + 上一个 7 天） |
| `--seed` | 20261209 | 固定种子，同参数必得同数据 |
| `--users` / `--products` / `--rooms` | 6000 / 120 / 26 | 维表规模 |
| `--uv-base` | 170 | 单场基础 UV，实际按场次权重浮动 |
| `--reset` | 关 | 先按外键逆序清空 21 张表 |
| `--host/--port/--user/--password/--database` | 127.0.0.1 / 3307 / dw_writer / … / live_dw | 连接参数，默认值来自 `.env.example` |

依赖只有一个 `pymysql`，用 `uv run --python 3.12 --no-project --with pymysql` 跑，不污染项目环境。选 `mysql_native_password` 认证也是为此——不必额外装 `cryptography`。

## 6. 指标口径（与 §12.4.2 一致，实现时踩过的坑都在这）

- **支付 GMV 不扣退款**。`gmv` 与 `refund_amount` 是两个独立指标，任何时候都不要写成 `gmv - refund`。
- **直播 GMV 按 `session_id` 归因**，未带 `session_id` 的订单算货架。`gmv_live + gmv_shelf = gmv` 必须恒等。
- **退款按 `applied_at`（申请时间）归日**，被拒绝（`status=3`）的不计金额。所以退款可能记在订单支付日之后，跨天是正常的。
- **UV 按 `user_id` 去重**；`dws_live_session_stat.uv` 是单场去重。
- **`dws_anchor_day.uv` / `ads_anchor_rank_day.uv` 是"该主播当日各场 UV 之和"**，不是跨场去重——同一个人看两场会被算两次。这是演示口径，写进语义层时要标明，否则模型容易答错。
- **转化率 = 支付人数 / 进入 UV**，不是订单数 / UV。
- **GPM = GMV / UV × 1000**，注意运算符优先级，`gmv / uv * 1000` 不能写成 `gmv / (uv * 1000)`。
- **场次时长秒数 = `end_time - start_time`**，场次可跨零点（最晚 21:00 开播、时长上限 4 小时）。
- **`dws_product_day` 的 `exposure_cnt` / `click_cnt` 是按支付件数放大估算的演示值**，只有 `gmv` / `pay_cnt` 可当真。这条必须在语义层标注，否则 GPM 类问题会被当成真实转化。
- **`dws_live_session_stat.refund_amount` 取该场次累计已退款**（场次只有一行，没有"申请日期"的切分位置），与明细按 `applied_at` 归日不冲突，但跨表相加时别重复计。

## 7. 一致性校验（每次改生成逻辑都要跑）

用 root 连 3307，六条恒等式当前全部为 0 差异：

| 校验 | 结果 |
| --- | --- |
| `ads_gmv_overview_day.gmv` 合计 = 已支付订单 `pay_amount` 合计 | 3,897,468.14 = 3,897,468.14 |
| `gmv_live + gmv_shelf` = `gmv` | 0 差异 |
| `dws_live_session_stat.gmv` 合计 = 直播订单 `pay_amount` 合计 | 2,825,471.23 = 2,825,471.23 |
| `dws_anchor_day.gmv` 合计 = 场次 `gmv` 合计 | 2,825,471.23 = 2,825,471.23 |
| `dws_product_day.gmv` 合计 = **已支付订单**的明细实付合计 | 3,896,236.14 = 3,896,236.14 |
| `ads_gmv_overview_day.refund_amount` 合计 = 退款单（排除已拒绝）合计 | 184,404.25 = 184,404.25 |

两个曾经踩过的坑，改脚本时别退回去：

1. **主播日必须按"下单日/场次日"建键**，不能按支付日。早期版本用支付日，跨零点支付的订单会被记到主播当天没开播的日期上，而 `session_cnt = 0` 的行会被跳过，结果主播日 GMV 合计比场次少 9,215.31。
2. **下单时间必须压到当天 23:20 之前、退款申请时间必须截断到区间末日 23:59:59**。否则支付时间跨到区间外、或退款申请落在"今天"，这些钱进不了 ads 日汇总，ads 退款合计会比退款单少 6,232.04。

另外 `dws_product_day.gmv` 与 `dwd_order_item` 全量明细合计天然不等（未支付/已取消订单的明细也算在明细表里），比对时必须加 `o.paid_at is not null`，否则是假差异。

## 8. 30 道评测题验证

`docs/eval/questions-v0.1.csv` 的 30 条 `gold_sql` 用 `t2sql_ro` 逐条执行，**30/30 返回非空**，覆盖 `ads_*` 三张、`dws_*` 五张和全部 `dim_*`。几个依赖数据分布的点：

- Q016 要求 `uv >= 100 AND conversion_rate IS NOT NULL`，当前有 27 个场次满足。
- Q019 按 `rank_no` 取类目榜，`category_l1` + `category_l2` 都展示。
- Q022 要求 `gmv > 0 AND refund_rate IS NOT NULL`。
- Q029 / Q030 需要 ≥ 15 天数据，`--days` 小于 15 会缺对比区间。

## 9. 已知限制

- 数据是合成数据，分布（客单价、类目结构、退款率）按经验设的，不追求和任何真实店铺对齐；做准确率评测够用，做业务结论不够。
- `ads_category_rank_day` 的类目榜按当日 GMV 取前 10，类目数不足 10 时行数会少于 10×天数。
- 场次 UV 与主播日 UV 不可加性（见 §6），聚合类问题在语义层要写清楚。
- 时区固定 `+08:00`，不处理跨时区直播。