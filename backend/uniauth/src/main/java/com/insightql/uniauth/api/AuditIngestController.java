package com.insightql.uniauth.api;

import com.insightql.uniauth.audit.AuditIngestService;
import com.insightql.uniauth.audit.AuditIngestService.Ingest;
import com.insightql.uniauth.audit.AuditIngestService.Outcome;
import com.insightql.uniauth.common.ApiException;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 平台审计事件接入：批量、幂等、服务身份。
 *
 * <p>这条链路是「认证中心是唯一审计库」的落地点：平台只写自己的 outbox，投递到这里入账，
 * 每日对账再拿 uniauth.audit_event 的按事件计数和平台侧应产生条数比，差异非 0 就是 P1。
 *
 * <p>只认服务令牌（`X-Service-Token`），不认用户令牌：用户不该有往审计库写事件的能力。
 */
@RestController
@RequestMapping("/api/v1/audit")
public class AuditIngestController {

    private static final ZoneId ZONE = ZoneId.of("Asia/Shanghai");
    private static final int MAX_BATCH = 200;

    private final AuditIngestService service;
    private final String internalToken;

    public AuditIngestController(AuditIngestService service,
                                 @Value("${uniauth.internal.token:dev-service-token}") String internalToken) {
        this.service = service;
        this.internalToken = internalToken;
    }

    /** 单条事件的线上格式；字段与 `docs/03` §4.1 审计上报契约一一对应。 */
    public record EventPayload(String event_id, String app, String event, String subject, String object,
                               String result, String reason, String trace_id, String policy_hash,
                               String ts, String ip, String ua) {
    }

    public record BatchRequest(List<EventPayload> events) {
    }

    public record BatchResponse(int accepted, int duplicated, int rejected) {
    }

    public record StatsResponse(String app, String day, long total, Map<String, Long> events) {
    }

    @PostMapping("/events")
    public BatchResponse ingest(@RequestBody BatchRequest request,
                               @RequestHeader(value = "X-Service-Token", required = false) String token) {
        requireService(token);
        if (request == null || request.events() == null || request.events().isEmpty()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "events 不能为空");
        }
        if (request.events().size() > MAX_BATCH) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "单批最多 " + MAX_BATCH + " 条");
        }
        List<Ingest> events = request.events().stream().map(AuditIngestController::toIngest).toList();
        Outcome outcome = service.ingest(events);
        return new BatchResponse(outcome.accepted(), outcome.duplicated(), outcome.rejected());
    }

    /** 每日对账数据源：按 app + 事件名聚合当天条数。 */
    @GetMapping("/stats")
    public StatsResponse stats(@RequestParam(defaultValue = "text2sql") String app,
                              @RequestParam(required = false) String day,
                              @RequestHeader(value = "X-Service-Token", required = false) String token) {
        requireService(token);
        LocalDate date = day == null || day.isBlank() ? LocalDate.now(ZONE) : LocalDate.parse(day);
        OffsetDateTime start = date.atStartOfDay(ZONE).toOffsetDateTime();
        OffsetDateTime end = date.plusDays(1).atStartOfDay(ZONE).toOffsetDateTime();
        Map<String, Long> counts = new LinkedHashMap<>(service.countByEvent(app, start, end));
        long total = counts.values().stream().mapToLong(Long::longValue).sum();
        return new StatsResponse(app, date.toString(), total, counts);
    }

    private void requireService(String token) {
        if (token == null || !token.equals(internalToken)) {
            throw new ApiException(HttpStatus.FORBIDDEN, "AUTHZ_DENIED", "服务令牌不正确");
        }
    }

    private static Ingest toIngest(EventPayload payload) {
        return new Ingest(
                payload.event_id(),
                parseTs(payload.ts()),
                payload.subject(),
                payload.app() == null || payload.app().isBlank() ? "text2sql" : payload.app(),
                payload.event(),
                payload.object(),
                payload.result(),
                payload.reason(),
                payload.trace_id(),
                payload.policy_hash(),
                payload.ip(),
                payload.ua());
    }

    private static OffsetDateTime parseTs(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return OffsetDateTime.parse(raw);
        } catch (RuntimeException exception) {
            // 时间格式不对不阻断入账：取证价值大于精确时间，落库里用 now() 兜底
            return null;
        }
    }
}
