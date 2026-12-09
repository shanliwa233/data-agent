package com.insightql.uniauth.config;

import com.insightql.uniauth.common.TraceIdFilter;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.UUID;
import org.springframework.http.MediaType;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * 授权端点前置校验：必须带 code_challenge 且 method=S256，否则直接 400。
 * 不把缺 PKCE 的请求交给 Spring Authorization Server 做错误重定向，避免客户端拿不到明确失败。
 */
public class PkceRequiredFilter extends OncePerRequestFilter {

    private static final String AUTHORIZE_PATH = "/oauth/authorize";

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        if (!"GET".equals(request.getMethod()) || !AUTHORIZE_PATH.equals(request.getRequestURI())) {
            chain.doFilter(request, response);
            return;
        }

        String challenge = request.getParameter("code_challenge");
        String method = request.getParameter("code_challenge_method");
        if (challenge != null && !challenge.isBlank() && "S256".equals(method)) {
            chain.doFilter(request, response);
            return;
        }

        response.setStatus(HttpServletResponse.SC_BAD_REQUEST);
        response.setCharacterEncoding(StandardCharsets.UTF_8.name());
        response.setContentType(MediaType.APPLICATION_JSON_VALUE);
        String traceId = TraceIdFilter.currentTraceId(request);
        if (traceId.isBlank()) {
            traceId = UUID.randomUUID().toString().replace("-", "");
        }
        response.getWriter().write("{\"code\":\"INVALID_ARGUMENT\",\"message\":\"缺少 PKCE code_challenge（必须 S256）\","
                + "\"trace_id\":\"" + traceId + "\",\"details\":{}}");
    }
}
