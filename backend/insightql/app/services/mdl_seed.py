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

#: 20 条术语：标准词 + 口语同义词，发布 MDL 后写入 term 表。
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
    ("类目", ("品类", "商品类目", "一级类目"), "column:dim_product.category_l1"),
    ("品牌", ("品牌名", "brand"), "column:dim_product.brand_name"),
    ("商品", ("宝贝", "SKU", "单品"), "column:dim_product.product_id"),
    ("峰值在线", ("最高在线", "同时在线峰值"), "column:dws_live_session_stat.peak_online"),
    ("加购", ("加购件数", "加购物车"), "column:dws_live_session_stat.add_cart_cnt"),
    ("停留时长", ("人均停留", "平均停留秒数"), "column:dws_live_session_stat.avg_stay_sec"),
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
    """幂等灌入 MDL v1：已有版本则跳过；返回是否真的写入了。"""
    async with factory() as session:
        result = await session.execute(
            text("SELECT id FROM t2sql.datasource WHERE code = 'live_dw'")
        )
        datasource_id = result.scalar_one_or_none()
    if datasource_id is None:
        return False
    datasource_id = int(datasource_id)
    if await store.list_versions(datasource_id):
        return False

    mdl = MDL_V1.model_dump(mode="json")
    model_id = await store.create_draft(datasource_id, mdl)
    await store.save_draft(model_id, mdl, MDL_V1.metrics, "MDL v1 初始口径")
    await store.save_join_paths(model_id, join_paths(datasource_id))
    await service.publish(
        model_id,
        changelog="MDL v1：8 个指标 / 20 条术语 / 12 条 Join 路径，口径按 dw-dataset §6",
        operator="system",
    )
    for term in terms(datasource_id):
        await service.save_term(term)
    return True