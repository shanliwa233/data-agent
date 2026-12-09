package com.insightql.uniauth.common;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.util.UUID;
import java.util.regex.Pattern;
import org.slf4j.MDC;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * 链路 ID：优先透传 W3C traceparent，缺失时新建；写入 MDC 与响应头，便于日志串联。
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE)
public class TraceIdFilter extends OncePerRequestFilter {

    public static final String TRACE_ID_ATTR = "trace_id";
    private static final Pattern TRACE_ID = Pattern.compile("[0-9a-f]{32}");
    private static final String MDC_KEY = "trace_id";

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        String traceId = fromTraceparent(request.getHeader("traceparent"));
        request.setAttribute(TRACE_ID_ATTR, traceId);
        response.setHeader("X-Trace-Id", traceId);
        MDC.put(MDC_KEY, traceId);
        try {
            chain.doFilter(request, response);
        } finally {
            MDC.remove(MDC_KEY);
        }
    }

    static String fromTraceparent(String traceparent) {
        if (traceparent != null) {
            String[] parts = traceparent.split("-");
            if (parts.length >= 2 && TRACE_ID.matcher(parts[1]).matches()) {
                return parts[1];
            }
        }
        return UUID.randomUUID().toString().replace("-", "");
    }

    public static String currentTraceId(HttpServletRequest request) {
        Object value = request.getAttribute(TRACE_ID_ATTR);
        return value instanceof String traceId ? traceId : "";
    }
}
