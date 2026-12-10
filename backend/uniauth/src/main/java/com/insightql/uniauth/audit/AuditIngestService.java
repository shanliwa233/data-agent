package com.insightql.uniauth.audit;

import java.time.OffsetDateTime;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 平台审计事件接入：校验 → 幂等抢占 → 链式哈希 → 落库。
 *
 * <p>写入必须复用 {@link AuditEventWriter} 同一套哈希链（prev_hash 链到上一行、hash 用同一个
 * {@link AuditHasher}），否则平台事件和认证事件会形成两条互不相连的链，篡改检测就失效了。
 *
 * <p>与 {@link AuditEventWriter} 的差别只有两点：时间取自事件发生时间（不是入库时间），
 * ip / ua / trace_id 取自事件本身（不是当前 HTTP 请求），所以不能直接调它的 write()。
 */
@Service
public class AuditIngestService {

    private static final String ZERO_HASH = "0".repeat(64);
    private static final Set<String> RESULTS = Set.of("success", "failed", "denied", "blocked");

    private final AuditIngestMapper mapper;

    public AuditIngestService(AuditIngestMapper mapper) {
        this.mapper = mapper;
    }

    /** 单条待入账事件；由控制器把请求 JSON 映射过来。 */
    public record Ingest(String eventId, OffsetDateTime ts, String subject, String app, String event,
                         String object, String result, String reason, String traceId,
                         String policyHash, String ip, String ua) {
    }

    public record Outcome(int accepted, int duplicated, int rejected) {
    }

    @Transactional
    public Outcome ingest(List<Ingest> events) {
        if (events == null || events.isEmpty()) {
            return new Outcome(0, 0, 0);
        }
        mapper.lockChain();

        int accepted = 0;
        int duplicated = 0;
        int rejected = 0;
        for (Ingest event : events) {
            String eventId = trim(event.eventId(), 64);
            if (eventId == null || trim(event.event(), 48) == null) {
                // 没有 event_id 就无法幂等，没有 event 名就无法对账，直接拒收（由平台侧看 rejected 排查）
                rejected++;
                continue;
            }
            if (mapper.claim(eventId) == 0) {
                duplicated++;
                continue;
            }
            String subject = trim(event.subject(), 64);
            String app = trim(event.app(), 32);
            String name = trim(event.event(), 48);
            String object = trim(event.object(), 128);
            String result = normalizeResult(event.result());
            String reason = trim(event.reason(), 64);
            String traceId = trim(event.traceId(), 32);
            String policyHash = trim(event.policyHash(), 16);

            Map<String, Object> payload = new LinkedHashMap<>();
            payload.put("subject", subject);
            payload.put("app", app);
            payload.put("event", name);
            payload.put("object", object);
            payload.put("result", result);
            payload.put("reason", reason);
            payload.put("policy_hash", policyHash);

            String prevHash = mapper.findLastHash();
            String hash = AuditHasher.hash(prevHash == null ? ZERO_HASH : prevHash, payload);
            mapper.insert(event.ts(), subject, app, name, object, result, reason,
                    trim(event.ip(), 64), trim(event.ua(), 255), traceId, policyHash,
                    prevHash == null ? ZERO_HASH : prevHash, hash);
            accepted++;
        }
        return new Outcome(accepted, duplicated, rejected);
    }

    /** 按应用 + 自然日（Asia/Shanghai）聚合事件条数，供平台侧每日对账。 */
    public Map<String, Long> countByEvent(String app, OffsetDateTime start, OffsetDateTime end) {
        Map<String, Long> counts = new LinkedHashMap<>();
        for (Map<String, Object> row : mapper.countByEvent(app, start, end)) {
            counts.put(String.valueOf(row.get("event")), ((Number) row.get("total")).longValue());
        }
        return counts;
    }

    private static String normalizeResult(String raw) {
        String value = raw == null ? "" : raw.trim().toLowerCase();
        return RESULTS.contains(value) ? value : "failed";
    }

    private static String trim(String value, int max) {
        if (value == null) {
            return null;
        }
        String trimmed = value.trim();
        if (trimmed.isEmpty()) {
            return null;
        }
        return trimmed.length() <= max ? trimmed : trimmed.substring(0, max);
    }
}
