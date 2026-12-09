"""MDL v1 首批内容（P1-08）：8 个指标 + 20 条术语 + 12 条 Join 路径。

口径全部来自 `docs/05-development/dw-dataset.md` §6 与 `docs/02` §12.4；表中的表与列
只取只读账号可见的 14 张（6 dim + 5 dws + 3 ads），dwd 明细不进语义层。
"""

from __future__ import annotations

from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories.semantic import DbSemanticStore
from app.schemas.semantic import (
    JoinPathCreate,
    MdlDimension,
    MdlDocument,
    MdlEntity,
    MdlHierarchy,
    MdlMetric,
    MdlSynonym,
    TermCreate,
)
from app.services.semantic_service import SemanticService

_ENTITIES: Final[tuple[MdlEntity, ...]] = (
    MdlEntity(name="date", table="dim_date", primary_key="date_key"),
    MdlEntity(name="user", table="dim_user", primary_key="user_id"),
    MdlEntity(name="anchor", table="dim_anchor", primary_key="anchor_id"),
    MdlEntity(name="room", table="dim_room", primary_key="room_id"),
    MdlEntity(name="product", table="dim_product", primary_key="product_id"),
    MdlEntity(name="sku", table="dim_sku", primary_key="sku_id"),
    MdlEntity(name="session", table="dws_live_session_stat", primary_key="session_id"),
    MdlEntity(name="anchor_day", table="dws_anchor_day", primary_key="anchor_id,dt"),
    MdlEntity(name="product_day", table="dws_product_day", primary_key="product_id,dt"),
    MdlEntity(name="room_hour", table="dws_room_hour", primary_key="room_id,dt,hour_no"),
    MdlEntity(name="funnel_day", table="dws_funnel_day", primary_key="dt"),
    MdlEntity(name="gmv_overview", table="ads_gmv_overview_day", primary_key="dt"),
    MdlEntity(name="anchor_rank", table="ads_anchor_rank_day", primary_key="dt,rank_no"),
    MdlEntity(
        name="category_rank",
        table="ads_category_rank_day",
        primary_key="dt,category_l1,category_l2",
    ),
)

_DIMENSIONS: Final[tuple[MdlDimension, ...]] = (
    MdlDimension(name="region", column="dim_user.region"),
    MdlDimension(name="city_level", column="dim_user.city_level"),
    MdlDimension(name="gender", column="dim_user.gender"),
    MdlDimension(name="anchor_level", column="dim_anchor.anchor_level"),
    MdlDimension(name="room_type", column="dim_room.room_type"),
    MdlDimension(name="category_l1", column="dim_product.category_l1"),
    MdlDimension(name="category_l2", column="dim_product.category_l2"),
    MdlDimension(name="category_l3", column="dim_product.category_l3"),
    MdlDimension(name="brand", column="dim_product.brand_name"),
    MdlDimension(name="product", column="dim_product.product_name"),
    MdlDimension(name="stat_date", column="ads_gmv_overview_day.dt", type="time"),
    MdlDimension(name="session_date", column="dws_live_session_stat.dt", type="time"),
)

_METRICS: Final[tuple[MdlMetric, ...]] = (
    MdlMetric(
        code="gmv_paid",
        name="支付 GMV",
        definition="支付时间在周期内的实付金额之和，不扣退款；与退款金额是两个独立指标",
        expr="sum(gmv)",
        depends_tables=["ads_gmv_overview_day", "dws_live_session_stat", "dws_anchor_day"],
        unit="元",
    ),
    MdlMetric(
        code="uv_enter",
        name="观看 UV",
        definition="进入直播间的人数，按 user_id 去重；主播日 UV 是各场之和，不可跨场去重",
        expr="sum(uv)",
        depends_tables=["dws_live_session_stat", "dws_anchor_day"],
        unit="人",
    ),
    MdlMetric(
        code="conversion_rate",
        name="转化率",
        definition="支付人数 / 进入 UV，不是支付订单数 / UV",
        expr="sum(pay_user_cnt) / nullif(sum(uv), 0)",
        depends_tables=["dws_live_session_stat"],
        unit="%",
    ),
    MdlMetric(
        code="refund_rate",
        name="退款率",
        definition="退款金额 / 支付 GMV；退款按申请时间归日，被拒绝的退款不计金额",
        expr="sum(refund_amount) / nullif(sum(gmv), 0)",
        depends_tables=["ads_gmv_overview_day", "dws_anchor_day"],
        unit="%",
    ),
    MdlMetric(
        code="gpm",
        name="GPM",
        definition="每千次观看成交额 = GMV / UV × 1000，注意不能写成 GMV / (UV × 1000)",
        expr="sum(gmv) / nullif(sum(uv), 0) * 1000",
        depends_tables=["dws_live_session_stat", "ads_anchor_rank_day"],
        unit="元",
    ),
    MdlMetric(
        code="avg_order_value",
        name="客单价",
        definition="支付 GMV / 支付订单数，按订单去重，不含未支付与已取消",
        expr="sum(gmv) / nullif(sum(pay_order_cnt), 0)",
        depends_tables=["ads_gmv_overview_day", "dws_anchor_day"],
        unit="元",
    ),
    MdlMetric(
        code="live_gmv_ratio",
        name="直播 GMV 占比",
        definition="直播渠道 GMV / 总 GMV；未带 session_id 的订单算货架，二者恒等于大盘 GMV",
        expr="sum(live_gmv) / nullif(sum(gmv), 0)",
        depends_tables=["ads_gmv_overview_day"],
        unit="%",
    ),
    MdlMetric(
        code="session_duration_min",
        name="开播时长",
        definition="场次直播时长之和（分钟）；场次可跨零点，单场上限 4 小时",
        expr="sum(live_minutes)",
        depends_tables=["dws_anchor_day"],
        unit="分钟",
    ),
)

_HIERARCHIES: Final[tuple[MdlHierarchy, ...]] = (
    MdlHierarchy(name="category", levels=["category_l1", "category_l2", "category_l3"]),
    MdlHierarchy(name="region_path", levels=["region", "city_level"]),
    MdlHierarchy(name="anchor_path", levels=["anchor_level"]),
    MdlHierarchy(name="time_path", levels=["stat_date", "session_date"]),
)

_SYNONYMS: Final[tuple[MdlSynonym, ...]] = (
    MdlSynonym(word="支付GMV", target="metric:gmv_paid"),
    MdlSynonym(word="观看人数", target="metric:uv_enter"),
    MdlSynonym(word="转化率", target="metric:conversion_rate"),
    MdlSynonym(word="退款率", target="metric:refund_rate"),
    MdlSynonym(word="GPM", target="metric:gpm"),
    MdlSynonym(word="客单价", target="metric:avg_order_value"),
    MdlSynonym(word="直播GMV占比", target="metric:live_gmv_ratio"),
    MdlSynonym(word="开播时长", target="metric:session_duration_min"),
    MdlSynonym(word="大区", target="column:dim_user.region"),
    MdlSynonym(word="城市等级", target="column:dim_user.city_level"),
    MdlSynonym(word="主播", target="column:dim_anchor.anchor_id"),
    MdlSynonym(word="主播等级", target="column:dim_anchor.anchor_level"),
    MdlSynonym(word="直播间", target="table:dim_room"),
    MdlSynonym(word="场次", target="table:dws_live_session_stat"),
    MdlSynonym(word="类目", target="column:dim_product.category_l1"),
    MdlSynonym(word="品牌", target="column:dim_product.brand_name"),
    MdlSynonym(word="商品", target="column:dim_product.product_id"),
    MdlSynonym(word="峰值在线", target="column:dws_live_session_stat.peak_online"),
    MdlSynonym(word="加购", target="column:dws_live_session_stat.add_cart_cnt"),
    MdlSynonym(word="停留时长", target="column:dws_live_session_stat.avg_stay_sec"),
)

MDL_V1: Final = MdlDocument(
    entities=list(_ENTITIES),
    dimensions=list(_DIMENSIONS),
    metrics=list(_METRICS),
    hierarchies=list(_HIERARCHIES),
    synonyms=list(_SYNONYMS),
)

#: 60 条术语：标准词 + 口语/黑话同义词，发布 MDL 后写入 term 表。
TERMS: Final[tuple[tuple[str, tuple[str, ...], str], ...]] = (
    ("支付GMV", ("成交额", "带货额", "GMV", "销售额"), "metric:gmv_paid"),
    ("观看人数", ("UV", "在线人数", "观看UV", "看播人数"), "metric:uv_enter"),
    ("转化率", ("成交转化率", "支付转化率", "转化"), "metric:conversion_rate"),
    ("退款率", ("退货率", "退款占比"), "metric:refund_rate"),
    ("GPM", ("千次观看成交额", "千川GPM"), "metric:gpm"),
    ("客单价", ("平均客单", "平均订单金额", "AOV"), "metric:avg_order_value"),
    ("直播GMV占比", ("直播占比", "直播带货占比"), "metric:live_gmv_ratio"),
    ("开播时长", ("直播时长", "场次时长", "开播分钟数"), "metric:session_duration_min"),
    ("大区", ("区域", "地区", "region"), "column:dim_user.region"),
    ("城市等级", ("线级", "城市线级"), "column:dim_user.city_level"),
    ("主播", ("达人", "网红", "播主"), "column:dim_anchor.anchor_id"),
    ("主播等级", ("达人等级", "主播层级"), "column:dim_anchor.anchor_level"),
    ("直播间", ("房间", "room"), "table:dim_room"),
    ("场次", ("直播场次", "场", "场次明细"), "table:dws_live_session_stat"),
    ("类目", ("品类", "商品类目", "类目名称"), "column:dim_product.category_l1"),
    ("品牌", ("品牌名", "brand"), "column:dim_product.brand_name"),
    ("商品", ("宝贝", "单品"), "column:dim_product.product_id"),
    ("峰值在线", ("最高在线", "同时在线峰值"), "column:dws_live_session_stat.peak_online"),
    ("加购", ("加购件数", "加购物车"), "column:dws_live_session_stat.add_cart_cnt"),
    ("停留时长", ("人均停留", "平均停留秒数"), "column:dws_live_session_stat.avg_stay_sec"),
    ("曝光人数", ("曝光UV", "曝光量"), "column:dws_funnel_day.exposure_uv"),
    ("进入人数", ("进房人数", "进入UV"), "column:dws_funnel_day.enter_uv"),
    ("互动人数", ("互动UV", "参与互动人数"), "column:dws_funnel_day.interact_uv"),
    ("支付人数", ("成交人数", "付款人数"), "column:ads_gmv_overview_day.pay_user_cnt"),
    ("支付订单数", ("成交订单数", "付款订单数", "订单量"),
     "column:ads_gmv_overview_day.pay_order_cnt"),
    ("日活", ("DAU", "活跃用户数"), "column:ads_gmv_overview_day.dau"),
    ("退款金额", ("退货金额", "退款额"), "column:ads_gmv_overview_day.refund_amount"),
    ("直播GMV", ("直播成交额", "直播销售额"), "column:ads_gmv_overview_day.live_gmv"),
    ("货架GMV", ("非直播GMV", "商城GMV"), "column:ads_gmv_overview_day.shelf_gmv"),
    ("场次UV", ("单场观看人数", "场观"), "column:dws_live_session_stat.uv"),
    ("进入次数", ("进房次数", "进场次数"), "column:dws_live_session_stat.enter_cnt"),
    ("评论数", ("评论条数", "弹幕数"), "column:dws_live_session_stat.comment_cnt"),
    ("点赞数", ("点赞次数", "小心心"), "column:dws_live_session_stat.like_cnt"),
    ("新增关注", ("涨粉数", "新增粉丝"), "column:dws_live_session_stat.follow_cnt"),
    ("下单数", ("下单件数", "订单数"), "column:dws_live_session_stat.order_cnt"),
    ("商品日", ("商品成交", "商品日汇总", "商品销售"), "table:dws_product_day"),
    ("开播分钟", ("直播分钟数", "开播时长分钟"), "column:dws_anchor_day.live_minutes"),
    ("主播日UV", ("主播观看人数", "主播日观看"), "column:dws_anchor_day.uv"),
    ("商品曝光", ("曝光次数", "讲解曝光"), "column:dws_product_day.exposure_cnt"),
    ("商品点击", ("点击次数", "点击数"), "column:dws_product_day.click_cnt"),
    ("支付件数", ("成交件数", "卖出件数"), "column:dws_product_day.pay_item_cnt"),
    ("小时UV", ("每小时观看人数", "分时UV"), "column:dws_room_hour.uv"),
    ("小时GMV", ("分时GMV", "每小时成交额"), "column:dws_room_hour.gmv"),
    ("进入率", ("进房率", "曝光进入率"), "column:dws_funnel_day.enter_rate"),
    ("进房支付率", ("支付率", "进房转化率"), "column:dws_funnel_day.pay_rate"),
    ("排名", ("榜单名次", "rank"), "column:ads_anchor_rank_day.rank_no"),
    ("主播榜", ("达人榜", "带货榜"), "table:ads_anchor_rank_day"),
    ("类目榜", ("品类榜", "类目排名"), "table:ads_category_rank_day"),
    ("小时段", ("分时", "小时级", "每小时"), "table:dws_room_hour"),
    ("二级类目", ("二级品类", "L2类目"), "column:dim_product.category_l2"),
    ("性别", ("男女", "gender"), "column:dim_user.gender"),
    ("年龄段", ("年龄区间", "年纪"), "column:dim_user.age_range"),
    ("新客", ("新用户", "拉新用户"), "column:dim_user.is_new_user"),
    ("加购人数", ("加购UV",), "column:dws_funnel_day.add_cart_uv"),
    ("粉丝数", ("粉丝量", "关注人数"), "column:dim_anchor.follow_cnt"),
    ("机构", ("MCN", "公会"), "column:dim_anchor.agency_name"),
    ("直播间类型", ("自播还是达人", "room_type"), "column:dim_room.room_type"),
    ("SKU", ("规格", "单品规格"), "column:dim_sku.sku_id"),
    ("库存", ("可售库存", "stock"), "column:dim_sku.stock"),
    ("商品名称", ("货品名", "商品名"), "column:dim_product.product_name"),
)

#: 12 条 Join 路径：双向边，priority 小者优先；两端都必须是已声明实体表。
JOIN_PATHS: Final[tuple[tuple[str, str, str, str, str, int, str], ...]] = (
    ("dws_live_session_stat", "room_id", "dim_room", "room_id", "left", 10, "场次归属直播间"),
    ("dws_live_session_stat", "anchor_id", "dim_anchor", "anchor_id", "left", 10, "场次归属主播"),
    ("dws_live_session_stat", "dt", "dim_date", "date_key", "left", 20, "场次日期对齐日期维"),
    ("dws_anchor_day", "anchor_id", "dim_anchor", "anchor_id", "left", 10, "主播日汇总归属主播"),
    ("dws_anchor_day", "dt", "dim_date", "date_key", "left", 20, "主播日对齐日期维"),
    ("dws_product_day", "product_id", "dim_product", "product_id", "left", 10,
     "商品日汇总归属商品"),
    ("dws_product_day", "dt", "dim_date", "date_key", "left", 20, "商品日对齐日期维"),
    ("dws_room_hour", "room_id", "dim_room", "room_id", "left", 10, "小时流量归属直播间"),
    ("dws_room_hour", "dt", "dim_date", "date_key", "left", 20, "小时流量对齐日期维"),
    ("ads_gmv_overview_day", "dt", "dim_date", "date_key", "left", 20, "大盘日对齐日期维"),
    ("ads_anchor_rank_day", "anchor_id", "dim_anchor", "anchor_id", "left", 10, "主播榜归属主播"),
    ("dim_room", "anchor_id", "dim_anchor", "anchor_id", "left", 10, "直播间归属主播"),
)


def join_paths(datasource_id: int) -> list[JoinPathCreate]:
    return [
        JoinPathCreate(
            datasource_id=datasource_id,
            left_table=left_table,
            left_column=left_column,
            right_table=right_table,
            right_column=right_column,
            join_type=join_type,  # type: ignore[arg-type]
            priority=priority,
            note=note,
        )
        for (
            left_table,
            left_column,
            right_table,
            right_column,
            join_type,
            priority,
            note,
        ) in JOIN_PATHS
    ]


def terms(datasource_id: int) -> list[TermCreate]:
    return [
        TermCreate(
            datasource_id=datasource_id,
            word=word,
            synonyms=list(synonyms),
            target_type=target.split(":", 1)[0],  # type: ignore[arg-type]
            target_ref=target,
        )
        for word, synonyms, target in TERMS
    ]


async def ensure_semantic_seed(
    factory: async_sessionmaker[AsyncSession],
    service: SemanticService,
    store: DbSemanticStore,
) -> bool:
    """幂等灌入 MDL v1；已有版本不重建，但术语按 TERMS 全量对齐（W6 扩到 60 条）。"""
    async with factory() as session:
        result = await session.execute(
            text("SELECT id FROM t2sql.datasource WHERE code = 'live_dw'")
        )
        datasource_id = result.scalar_one_or_none()
    if datasource_id is None:
        return False
    datasource_id = int(datasource_id)
    created = False
    if not await store.list_versions(datasource_id):
        mdl = MDL_V1.model_dump(mode="json")
        model_id = await store.create_draft(datasource_id, mdl)
        await store.save_draft(model_id, mdl, MDL_V1.metrics, "MDL v1 初始口径")
        await store.save_join_paths(model_id, join_paths(datasource_id))
        await service.publish(
            model_id,
            changelog="MDL v1：8 个指标 / 60 条术语 / 12 条 Join 路径，口径按 dw-dataset §6",
            operator="system",
        )
        created = True
    # 术语用 upsert 对齐：新增术语在旧库上也会生效，不必重建 MDL 版本。
    for term in terms(datasource_id):
        await service.save_term(term)
    return created