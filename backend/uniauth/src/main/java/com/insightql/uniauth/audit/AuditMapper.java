package com.insightql.uniauth.audit;

import org.apache.ibatis.annotations.Insert;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

/**
 * 审计写入：只能 INSERT；应用账号已被 V2 迁移 REVOKE 掉 UPDATE / DELETE。
 */
@Mapper
public interface AuditMapper {

    @Select("SELECT hash FROM uniauth.audit_event ORDER BY id DESC LIMIT 1")
    String findLastHash();

    @Insert("""
            INSERT INTO uniauth.audit_event
                (ts, subject, app, event, object, result, reason, ip, ua, trace_id, policy_hash, prev_hash, hash)
            VALUES
                (now(), #{subject}, #{app}, #{event}, #{object}, #{result}, #{reason},
                 CAST(#{ip} AS inet), #{ua}, #{traceId}, #{policyHash}, #{prevHash}, #{hash})
            """)
    void insert(@Param("subject") String subject,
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
}
