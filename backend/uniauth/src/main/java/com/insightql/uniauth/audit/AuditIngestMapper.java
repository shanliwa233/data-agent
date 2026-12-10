package com.insightql.uniauth.audit;

import java.time.OffsetDateTime;
import java.util.List;
import java.util.Map;
import org.apache.ibatis.annotations.Insert;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

/**
 * 平台审计事件接入：幂等去重 + 带业务时间的写入 + 按事件聚合。
 *
 * <p>链式哈希要求串行：写入前先取事务级 advisory lock，多实例也只有一个事务能改链，
 * 事务结束自动释放，不存在「进程崩了锁不释放」的问题。
 */
@Mapper
public interface AuditIngestMapper {

    /** 事务级锁：数字键固定写死，避免与业务表锁互相等待。 */
    @Select("SELECT '' AS locked FROM (SELECT pg_advisory_xact_lock(920341)) AS chain_lock")
    String lockChain();

    /** 抢占 event_id：返回 1 表示首次入账，0 表示重复投递（幂等丢弃）。 */
    @Insert("""
            INSERT INTO uniauth.audit_ingest_seen (event_id)
            VALUES (#{eventId})
            ON CONFLICT (event_id) DO NOTHING
            """)
    int claim(@Param("eventId") String eventId);

    @Select("SELECT hash FROM uniauth.audit_event ORDER BY id DESC LIMIT 1")
    String findLastHash();

    @Insert("""
            INSERT INTO uniauth.audit_event
                (ts, subject, app, event, object, result, reason, ip, ua, trace_id, policy_hash, prev_hash, hash)
            VALUES
                (COALESCE(CAST(#{ts} AS timestamptz), now()), #{subject}, #{app}, #{event}, #{object},
                 #{result}, #{reason}, CAST(#{ip} AS inet), #{ua}, #{traceId}, #{policyHash},
                 #{prevHash}, #{hash})
            """)
    void insert(@Param("ts") OffsetDateTime ts,
                @Param("subject") String subject,
                @Param("app") String app,
                @Param("event") String event,
                @Param("object") String object,
                @Param("result") String result,
                @Param("reason") String reason,
                @Param("ip") String ip,
                @Param("ua") String ua,
                @Param("traceId") String traceId,
                @Param("policyHash") String policyHash,
                @Param("prevHash") String prevHash,
                @Param("hash") String hash);

    @Select("""
            SELECT event AS event, count(*) AS total
            FROM uniauth.audit_event
            WHERE app = #{app} AND ts >= CAST(#{start} AS timestamptz) AND ts < CAST(#{end} AS timestamptz)
            GROUP BY event
            ORDER BY event
            """)
    List<Map<String, Object>> countByEvent(@Param("app") String app,
                                           @Param("start") OffsetDateTime start,
                                           @Param("end") OffsetDateTime end);
}
