package com.insightql.uniauth.audit;

import jakarta.servlet.http.HttpServletRequest;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Optional;
import org.slf4j.MDC;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.context.request.RequestAttributes;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;

/**
 * 审计事件写入：单事务内取上一条 hash、算本条 hash、插入。
 * 单实例串行（synchronized），多实例下的链并发控制留给 W4 的认证侧收尾。
 */
@Service
public class AuditEventWriter {

    private static final String ZERO_HASH = "0".repeat(64);
    private static final int MAX_UA_LENGTH = 255;

    private final AuditMapper mapper;

    public AuditEventWriter(AuditMapper mapper) {
        this.mapper = mapper;
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public synchronized void write(String subject, String app, String event, String object,
                                   String result, String reason, String policyHash) {
        HttpServletRequest request = currentRequest();
        String ip = request == null ? null : request.getRemoteAddr();
        String userAgent = request == null ? null : truncate(request.getHeader("User-Agent"));
        String traceId = MDC.get("trace_id");

        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("subject", subject);
        payload.put("app", app);
        payload.put("event", event);
        payload.put("object", object);
        payload.put("result", result);
        payload.put("reason", reason);
        payload.put("policy_hash", policyHash);

        String prevHash = Optional.ofNullable(mapper.findLastHash()).orElse(ZERO_HASH);
        String hash = AuditHasher.hash(prevHash, payload);
        mapper.insert(subject, app, event, object, result, reason, ip, userAgent, traceId, policyHash, prevHash, hash);
    }

    private static HttpServletRequest currentRequest() {
        RequestAttributes attributes = RequestContextHolder.getRequestAttributes();
        if (attributes instanceof ServletRequestAttributes servletAttributes) {
            return servletAttributes.getRequest();
        }
        return null;
    }

    private static String truncate(String value) {
        if (value == null || value.length() <= MAX_UA_LENGTH) {
            return value;
        }
        return value.substring(0, MAX_UA_LENGTH);
    }
}
