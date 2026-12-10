-- 直播电商数仓（MySQL 8.0）——P0 首个数据源
-- 结构来源：docs/02-功能详细设计.md §12.4（DIM 6 张 / DWD 7 张 / DWS 5 张 / ADS 3 张，共 21 张）
-- 库名 live_dw；每张表、每个字段都带 COMMENT，注释即业务口径，是平台 Schema 同步与召回的语义来源。
-- 只在本地/测试环境使用：数据由 scripts/gen_dw_data.py 生成，不含任何真实用户信息。

CREATE DATABASE IF NOT EXISTS live_dw
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_0900_ai_ci;

USE live_dw;

SET NAMES utf8mb4;

-- ============================================================
-- DIM 维度层
-- ============================================================

CREATE TABLE IF NOT EXISTS dim_date (
  date_key     date        NOT NULL COMMENT '日期主键',
  year_no      smallint    NOT NULL COMMENT '年',
  quarter_no   tinyint     NOT NULL COMMENT '季度 1-4',
  month_no     tinyint     NOT NULL COMMENT '月 1-12',
  week_no      tinyint     NOT NULL COMMENT 'ISO 周序号',
  day_of_week  tinyint     NOT NULL COMMENT '星期几，1 周一 … 7 周日',
  is_weekend   tinyint     NOT NULL COMMENT '是否周末 1 是 0 否',
  is_holiday   tinyint     NOT NULL COMMENT '是否法定节假日 1 是 0 否',
  holiday_name varchar(32)          COMMENT '节假日名称，非节假日为空',
  PRIMARY KEY (date_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='日期维度：问数里所有「按天」条件的对齐基准';

CREATE TABLE IF NOT EXISTS dim_user (
  user_id        bigint      NOT NULL COMMENT '用户 ID',
  nickname_mask  varchar(32)          COMMENT '昵称脱敏值，如 李**',
  gender         tinyint              COMMENT '性别 1 男 2 女 0 未知',
  age_range      varchar(16)          COMMENT '年龄段，如 25-34',
  city_level     varchar(16)          COMMENT '城市等级，如 一线 / 二线 / 三线及以下',
  region         varchar(16)          COMMENT '所在大区，如 华东 / 华南 / 华北 / 西南，行级权限按此过滤',
  register_at    datetime             COMMENT '注册时间',
  first_order_at datetime             COMMENT '首单时间，未下单为空',
  member_level   tinyint              COMMENT '会员等级 0-5',
  is_new_user    tinyint     NOT NULL DEFAULT 0 COMMENT '是否统计周期内新客 1 是 0 否',
  PRIMARY KEY (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='用户维度（脱敏）：不含手机号、身份证、收货地址';

CREATE TABLE IF NOT EXISTS dim_anchor (
  anchor_id    bigint      NOT NULL COMMENT '主播 ID',
  anchor_name  varchar(64) NOT NULL COMMENT '主播昵称',
  anchor_level varchar(16)          COMMENT '主播等级，如 S / A / B / C',
  region       varchar(16)          COMMENT '主播所属大区，如 华东 / 华南 / 华北 / 西南，行级权限按此过滤',
  agency_id    bigint               COMMENT '所属机构 ID',
  agency_name  varchar(64)          COMMENT '所属机构名称，自播为空',
  follow_cnt   int                  COMMENT '累计粉丝数',
  live_days    int                  COMMENT '累计开播天数',
  join_date    date                 COMMENT '入驻日期',
  PRIMARY KEY (anchor_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='主播维度';

CREATE TABLE IF NOT EXISTS dim_room (
  room_id     bigint       NOT NULL COMMENT '直播间 ID',
  room_name   varchar(128) NOT NULL COMMENT '直播间名称',
  anchor_id   bigint       NOT NULL COMMENT '主主播 ID',
  room_type   varchar(16)  NOT NULL COMMENT '类型：self 品牌自播 / talent 达人带货',
  category_l1 varchar(32)           COMMENT '主营一级类目',
  status      tinyint      NOT NULL DEFAULT 1 COMMENT '状态 1 正常 0 关停',
  created_at  datetime              COMMENT '创建时间',
  PRIMARY KEY (room_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='直播间维度';

CREATE TABLE IF NOT EXISTS dim_product (
  product_id   bigint       NOT NULL COMMENT '商品 ID',
  product_name varchar(128) NOT NULL COMMENT '商品名称',
  category_l1  varchar(32)  NOT NULL COMMENT '一级类目，如 美妆',
  category_l2  varchar(32)           COMMENT '二级类目',
  category_l3  varchar(32)           COMMENT '三级类目',
  brand_id     bigint                COMMENT '品牌 ID',
  brand_name   varchar(64)           COMMENT '品牌名称',
  supplier_id  bigint                COMMENT '供应商 ID',
  list_price   decimal(10,2)         COMMENT '标价，元',
  status       tinyint      NOT NULL DEFAULT 1 COMMENT '状态 1 在售 0 下架',
  created_at   datetime              COMMENT '上架时间',
  PRIMARY KEY (product_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='商品维度';

CREATE TABLE IF NOT EXISTS dim_sku (
  sku_id     bigint       NOT NULL COMMENT 'SKU ID',
  product_id bigint       NOT NULL COMMENT '所属商品 ID',
  sku_name   varchar(128) NOT NULL COMMENT 'SKU 名称',
  spec       varchar(128)          COMMENT '规格描述，如 色号:01;容量:50ml',
  price      decimal(10,2) NOT NULL COMMENT 'SKU 标价，元',
  stock      int                   COMMENT '可售库存',
  status     tinyint      NOT NULL DEFAULT 1 COMMENT '状态 1 在售 0 下架',
  PRIMARY KEY (sku_id),
  KEY ix_sku_product (product_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='SKU 维度';

-- ============================================================
-- DWD 明细层（默认不对 Text2SQL 授权）
-- ============================================================

CREATE TABLE IF NOT EXISTS dwd_order (
  order_id        bigint        NOT NULL COMMENT '订单 ID',
  order_no        varchar(32)   NOT NULL COMMENT '订单号（对外）',
  user_id         bigint        NOT NULL COMMENT '下单用户 ID',
  room_id         bigint                 COMMENT '直播间 ID，非直播单为空',
  session_id      bigint                 COMMENT '直播场次 ID，GMV 归因用',
  anchor_id       bigint                 COMMENT '主播 ID',
  channel         varchar(16)   NOT NULL COMMENT '来源渠道：live 直播间 / video 短视频 / search 搜索 / other',
  order_status    tinyint       NOT NULL COMMENT '状态 1 待支付 2 已支付 3 已发货 4 已完成 5 已取消',
  total_amount    decimal(12,2) NOT NULL COMMENT '商品总额，元',
  discount_amount decimal(12,2) NOT NULL DEFAULT 0 COMMENT '优惠总额（券 + 活动），元',
  freight_amount  decimal(10,2) NOT NULL DEFAULT 0 COMMENT '运费，元',
  pay_amount      decimal(12,2) NOT NULL COMMENT '实付金额，元 = 商品总额 - 优惠 + 运费',
  coupon_id       bigint                 COMMENT '使用的优惠券 ID',
  created_at      datetime      NOT NULL COMMENT '下单时间',
  paid_at         datetime               COMMENT '支付时间，未支付为空',
  dt              date          NOT NULL COMMENT '分区日期，按下单时间',
  PRIMARY KEY (order_id),
  KEY ix_order_user (user_id, dt),
  KEY ix_order_session (session_id),
  KEY ix_order_paid (paid_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='订单明细：GMV 与转化率的最细粒度来源';

CREATE TABLE IF NOT EXISTS dwd_order_item (
  item_id         bigint        NOT NULL COMMENT '明细 ID',
  order_id        bigint        NOT NULL COMMENT '订单 ID',
  product_id      bigint        NOT NULL COMMENT '商品 ID',
  sku_id          bigint        NOT NULL COMMENT 'SKU ID',
  quantity        int           NOT NULL COMMENT '购买数量',
  item_price      decimal(10,2) NOT NULL COMMENT '成交单价，元',
  item_amount     decimal(12,2) NOT NULL COMMENT '行金额 = 单价 × 数量',
  discount_amount decimal(12,2) NOT NULL DEFAULT 0 COMMENT '行级优惠分摊，元',
  pay_amount      decimal(12,2) NOT NULL COMMENT '行实付金额，元',
  is_gift         tinyint       NOT NULL DEFAULT 0 COMMENT '是否赠品 1 是 0 否',
  dt              date          NOT NULL COMMENT '分区日期，与订单一致',
  PRIMARY KEY (item_id),
  KEY ix_item_order (order_id),
  KEY ix_item_product (product_id, dt)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='订单商品明细：商品 Top 与件单价分析的来源';

CREATE TABLE IF NOT EXISTS dwd_pay_flow (
  pay_id         bigint        NOT NULL COMMENT '支付流水 ID',
  order_id       bigint        NOT NULL COMMENT '订单 ID',
  user_id        bigint        NOT NULL COMMENT '付款用户 ID',
  pay_channel    varchar(16)   NOT NULL COMMENT '渠道：wechat / alipay / union / balance',
  amount         decimal(12,2) NOT NULL COMMENT '支付金额，元',
  status         tinyint       NOT NULL COMMENT '状态 1 成功 2 失败 3 处理中',
  transaction_no varchar(64)            COMMENT '第三方交易号',
  paid_at        datetime      NOT NULL COMMENT '支付完成时间',
  dt             date          NOT NULL COMMENT '分区日期',
  PRIMARY KEY (pay_id),
  KEY ix_pay_order (order_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='支付流水：与订单表对账，GMV 口径以本表成功流水为准时需注意重复支付';

CREATE TABLE IF NOT EXISTS dwd_refund (
  refund_id   bigint        NOT NULL COMMENT '退款单 ID',
  order_id    bigint        NOT NULL COMMENT '原订单 ID',
  refund_no   varchar(32)   NOT NULL COMMENT '退款单号',
  refund_type varchar(16)   NOT NULL COMMENT '类型：refund_only 仅退款 / return 退货退款',
  amount      decimal(12,2) NOT NULL COMMENT '退款金额，元',
  reason_code varchar(32)            COMMENT '原因码：quality 质量 / size 尺码 / logistics 物流 / no_reason 无理由',
  status      tinyint       NOT NULL COMMENT '状态 1 申请中 2 已退款 3 已拒绝',
  applied_at  datetime      NOT NULL COMMENT '申请时间',
  finished_at datetime               COMMENT '退款完成时间',
  dt          date          NOT NULL COMMENT '分区日期，按申请时间',
  PRIMARY KEY (refund_id),
  KEY ix_refund_order (order_id),
  KEY ix_refund_dt (dt)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='退款单：退款率口径来源';

CREATE TABLE IF NOT EXISTS dwd_live_session (
  session_id   bigint       NOT NULL COMMENT '场次 ID',
  room_id      bigint       NOT NULL COMMENT '直播间 ID',
  anchor_id    bigint       NOT NULL COMMENT '主播 ID',
  title        varchar(128)          COMMENT '场次标题',
  start_time   datetime     NOT NULL COMMENT '开播时间',
  end_time     datetime              COMMENT '下播时间，未结束为空',
  duration_min int                   COMMENT '时长分钟，未结束按当前时间算',
  live_status  tinyint      NOT NULL COMMENT '状态 1 直播中 2 已结束',
  goods_count  int                   COMMENT '上架商品数',
  dt           date         NOT NULL COMMENT '分区日期，按开播日期',
  PRIMARY KEY (session_id),
  KEY ix_session_room (room_id, dt)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='直播场次：所有直播相关指标的时间与归因骨架';

CREATE TABLE IF NOT EXISTS dwd_live_view_log (
  log_id       bigint      NOT NULL COMMENT '行为 ID',
  session_id   bigint      NOT NULL COMMENT '场次 ID',
  room_id      bigint      NOT NULL COMMENT '直播间 ID',
  user_id      bigint               COMMENT '用户 ID，游客为空',
  device_id    varchar(64)          COMMENT '设备 ID，游客去重用',
  event_type   varchar(16) NOT NULL COMMENT '事件：enter 进入 / leave 离开 / heartbeat 心跳',
  event_time   datetime    NOT NULL COMMENT '事件时间',
  stay_seconds int                  COMMENT '本次停留秒数，leave 事件有效',
  source       varchar(16)          COMMENT '进入来源：feed 推荐 / follow 关注 / share 分享 / search',
  device_type  varchar(16)          COMMENT '设备：ios / android / pc',
  dt           date        NOT NULL COMMENT '分区日期',
  PRIMARY KEY (log_id),
  KEY ix_view_session (session_id, dt),
  KEY ix_view_user (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='观看行为明细：UV、停留时长、峰值在线的基础数据，量级最大';

CREATE TABLE IF NOT EXISTS dwd_live_interact (
  interact_id   bigint      NOT NULL COMMENT '互动 ID',
  session_id    bigint      NOT NULL COMMENT '场次 ID',
  user_id       bigint      NOT NULL COMMENT '用户 ID',
  interact_type varchar(16) NOT NULL COMMENT '类型：comment 评论 / like 点赞 / follow 关注 / add_cart 加购 / share 分享',
  product_id    bigint               COMMENT '关联商品 ID，加购时有值',
  event_time    datetime    NOT NULL COMMENT '发生时间',
  dt            date        NOT NULL COMMENT '分区日期',
  PRIMARY KEY (interact_id),
  KEY ix_interact_session (session_id, dt, interact_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='直播互动明细：漏斗中间三层（互动、加购）的来源';

-- ============================================================
-- DWS 汇总层（Text2SQL 主要问数对象）
-- ============================================================

CREATE TABLE IF NOT EXISTS dws_live_session_stat (
  session_id      bigint        NOT NULL COMMENT '场次 ID',
  room_id         bigint        NOT NULL COMMENT '直播间 ID',
  anchor_id       bigint        NOT NULL COMMENT '主播 ID',
  region          varchar(16)            COMMENT '主播所属大区（冗余自 dim_anchor，用于行级权限过滤）',
  dt              date          NOT NULL COMMENT '开播日期',
  uv              int           NOT NULL COMMENT '观看人数（user_id 去重）',
  enter_cnt       int           NOT NULL COMMENT '进入次数（含同一人多进）',
  peak_online     int                    COMMENT '峰值同时在线人数',
  avg_stay_sec    int                    COMMENT '人均停留秒数',
  comment_cnt     int                    COMMENT '评论条数',
  like_cnt        int                    COMMENT '点赞次数',
  follow_cnt      int                    COMMENT '新增关注数',
  add_cart_cnt    int                    COMMENT '加购件数',
  order_cnt       int                    COMMENT '下单数（含未支付）',
  pay_order_cnt   int                    COMMENT '支付订单数',
  pay_user_cnt    int                    COMMENT '支付人数',
  gmv             decimal(14,2) NOT NULL DEFAULT 0 COMMENT '支付 GMV，元',
  refund_amount   decimal(14,2) NOT NULL DEFAULT 0 COMMENT '退款金额，元',
  conversion_rate decimal(6,4)           COMMENT '转化率 = 支付人数 / UV',
  gpm             decimal(12,2)          COMMENT '每千次观看成交额，元',
  PRIMARY KEY (session_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='场次汇总：单场复盘的主表，Text2SQL 高频访问';

CREATE TABLE IF NOT EXISTS dws_anchor_day (
  anchor_id     bigint        NOT NULL COMMENT '主播 ID',
  region        varchar(16)            COMMENT '主播所属大区（冗余自 dim_anchor，用于行级权限过滤）',
  dt            date          NOT NULL COMMENT '统计日期',
  session_cnt   int           NOT NULL COMMENT '开播场次数',
  live_minutes  int           NOT NULL COMMENT '开播总时长，分钟',
  uv            int           NOT NULL COMMENT '观看人数（该主播当日各场 UV 之和，同人看两场计两次）',
  peak_online   int                    COMMENT '当日峰值同时在线',
  gmv           decimal(14,2) NOT NULL DEFAULT 0 COMMENT '支付 GMV，元',
  pay_order_cnt int           NOT NULL DEFAULT 0 COMMENT '支付订单数',
  pay_user_cnt  int           NOT NULL DEFAULT 0 COMMENT '支付人数',
  refund_amount decimal(14,2) NOT NULL DEFAULT 0 COMMENT '退款金额，元',
  refund_rate   decimal(6,4)           COMMENT '退款率 = 退款金额 / GMV',
  avg_price     decimal(10,2)          COMMENT '客单价，元',
  PRIMARY KEY (anchor_id, dt)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='主播日汇总：主播排行与人效分析';

CREATE TABLE IF NOT EXISTS dws_product_day (
  product_id    bigint        NOT NULL COMMENT '商品 ID',
  dt            date          NOT NULL COMMENT '统计日期',
  exposure_cnt  int                    COMMENT '直播讲解曝光次数（商品上播次数）',
  click_cnt     int                    COMMENT '商品点击次数',
  add_cart_cnt  int                    COMMENT '加购件数',
  pay_item_cnt  int           NOT NULL DEFAULT 0 COMMENT '支付件数',
  gmv           decimal(14,2) NOT NULL DEFAULT 0 COMMENT '支付 GMV，元',
  refund_amount decimal(14,2) NOT NULL DEFAULT 0 COMMENT '退款金额，元',
  refund_rate   decimal(6,4)           COMMENT '退款率',
  PRIMARY KEY (product_id, dt)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='商品日汇总：选品与爆品分析';

CREATE TABLE IF NOT EXISTS dws_room_hour (
  room_id   bigint        NOT NULL COMMENT '直播间 ID',
  region    varchar(16)            COMMENT '直播间所属主播的大区（冗余自 dim_anchor）',
  dt        date          NOT NULL COMMENT '统计日期',
  hour_no   tinyint       NOT NULL COMMENT '小时 0-23',
  uv        int           NOT NULL COMMENT '该小时观看人数',
  enter_cnt int           NOT NULL COMMENT '进入次数',
  order_cnt int           NOT NULL DEFAULT 0 COMMENT '下单数',
  gmv       decimal(14,2) NOT NULL DEFAULT 0 COMMENT '支付 GMV，元',
  PRIMARY KEY (room_id, dt, hour_no)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='直播间小时粒度：看「几点卖得好」，支撑按小时的热力与趋势图';

CREATE TABLE IF NOT EXISTS dws_funnel_day (
  dt           date    NOT NULL COMMENT '统计日期',
  exposure_uv  int     NOT NULL COMMENT '曝光人数（信息流 + 关注页看到直播卡片）',
  enter_uv     int     NOT NULL COMMENT '进入直播间人数',
  interact_uv  int     NOT NULL COMMENT '互动人数（评论/点赞/分享任一）',
  add_cart_uv  int     NOT NULL COMMENT '加购人数',
  order_uv     int     NOT NULL COMMENT '下单人数',
  pay_uv       int     NOT NULL COMMENT '支付人数',
  enter_rate   decimal(6,4) COMMENT '进入率 = 进入人数 / 曝光人数',
  pay_rate     decimal(6,4) COMMENT '支付转化率 = 支付人数 / 进入人数',
  PRIMARY KEY (dt)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='直播漏斗日汇总：六层 UV 逐层去重，漏斗图专用';

-- ============================================================
-- ADS 应用层
-- ============================================================

CREATE TABLE IF NOT EXISTS ads_gmv_overview_day (
  dt              date          NOT NULL COMMENT '统计日期',
  region          varchar(16)   NOT NULL COMMENT '买家所属大区，按大区分别汇总',
  gmv             decimal(16,2) NOT NULL COMMENT '支付 GMV，元（不扣退款）',
  pay_order_cnt   int           NOT NULL COMMENT '支付订单数',
  pay_user_cnt    int           NOT NULL COMMENT '支付人数',
  avg_order_value decimal(10,2)          COMMENT '客单价 = GMV / 支付订单数',
  refund_amount   decimal(16,2) NOT NULL DEFAULT 0 COMMENT '退款金额，元',
  refund_rate     decimal(6,4)           COMMENT '退款率',
  live_gmv        decimal(16,2) NOT NULL DEFAULT 0 COMMENT '直播渠道 GMV，元',
  shelf_gmv       decimal(16,2) NOT NULL DEFAULT 0 COMMENT '非直播（短视频/搜索/店铺）GMV，元',
  live_gmv_ratio  decimal(6,4)           COMMENT '直播 GMV 占比',
  dau             int                    COMMENT '当日活跃用户数',
  PRIMARY KEY (dt, region)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='大盘日汇总：按买家大区分行，看板首屏与「昨天卖了多少」类问题直接命中';

CREATE TABLE IF NOT EXISTS ads_anchor_rank_day (
  dt            date          NOT NULL COMMENT '统计日期',
  region        varchar(16)   NOT NULL COMMENT '主播所属大区，按大区分别排名',
  rank_no       int           NOT NULL COMMENT '大区内排名，从 1 开始',
  anchor_id     bigint        NOT NULL COMMENT '主播 ID',
  anchor_name   varchar(64)   NOT NULL COMMENT '主播昵称',
  gmv           decimal(14,2) NOT NULL COMMENT '支付 GMV，元',
  pay_order_cnt int           NOT NULL COMMENT '支付订单数',
  uv            int           NOT NULL COMMENT '观看人数',
  gpm           decimal(12,2)          COMMENT '每千次观看成交额，元',
  PRIMARY KEY (dt, region, rank_no),
  KEY ix_rank_anchor (anchor_id, dt)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='主播日排行：取每日 Top 20，避免问数时全表排序';

CREATE TABLE IF NOT EXISTS ads_category_rank_day (
  dt          date        NOT NULL COMMENT '统计日期',
  rank_no     int         NOT NULL COMMENT '排名，从 1 开始',
  category_l1 varchar(32) NOT NULL COMMENT '一级类目',
  category_l2 varchar(32) NOT NULL DEFAULT '' COMMENT '二级类目；按一级汇总时为空串（主键不允许 NULL）',
  gmv         decimal(14,2) NOT NULL COMMENT '支付 GMV，元',
  order_cnt   int         NOT NULL COMMENT '支付订单数',
  refund_rate decimal(6,4)          COMMENT '退款率',
  PRIMARY KEY (dt, category_l1, category_l2),
  KEY ix_rank_category (dt, rank_no)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='类目日排行：类目结构与退款异常定位';

-- 说明：docs/02 §12.4.6 把 category_l2 写成可空，但它是主键列（MySQL 会把主键列隐式改成
-- NOT NULL）。这里显式写成 NOT NULL DEFAULT ''，按一级类目汇总时填空串，语义不变。