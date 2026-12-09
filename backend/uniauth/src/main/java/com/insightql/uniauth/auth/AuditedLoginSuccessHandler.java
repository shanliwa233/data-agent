package com.insightql.uniauth.auth;

import com.insightql.uniauth.audit.AuditEventWriter;
import com.insightql.uniauth.identity.IdentityMapper;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import org.springframework.security.core.Authentication;
import org.springframework.security.web.authentication.AuthenticationSuccessHandler;
import org.springframework.security.web.authentication.SavedRequestAwareAuthenticationSuccessHandler;
import org.springframework.stereotype.Component;

/**
 * 登录成功：先写 login.success 审计（失败则登录失败，审计不可丢），
 * 再按表单里的 redirect 回 SPA 入口；没有 redirect 时退回 saved request（OAuth 授权码流程靠它）。
 */
@Component
public class AuditedLoginSuccessHandler implements AuthenticationSuccessHandler {

    private final AuditEventWriter auditWriter;
    private final IdentityMapper identityMapper;
    private final LoginAttemptService attempts;
    private final AuthenticationSuccessHandler delegate = new SavedRequestAwareAuthenticationSuccessHandler();

    public AuditedLoginSuccessHandler(AuditEventWriter auditWriter, IdentityMapper identityMapper,
                                      LoginAttemptService attempts) {
        this.auditWriter = auditWriter;
        this.identityMapper = identityMapper;
        this.attempts = attempts;
    }

    @Override
    public void onAuthenticationSuccess(HttpServletRequest request, HttpServletResponse response,
                                       Authentication authentication) throws IOException, ServletException {
        String subject = authentication.getName();
        if (authentication.getPrincipal() instanceof DbUserDetails details) {
            attempts.onSuccess(details.getLoginName());
        }
        auditWriter.write(subject, "uniauth", "login.success", "user:" + subject, "success", null, null);
        identityMapper.touchLastLogin(subject);
        String redirect = request.getParameter("redirect");
        if (isSafeLocalPath(redirect)) {
            // 显式站内回跳优先于 saved request：SPA 的 401 XHR 不该成为登录后的落点。
            // 用相对 Location（不经 sendRedirect 的绝对化），开发期经 Vite 代理也能回到 5174。
            response.setStatus(HttpServletResponse.SC_FOUND);
            response.setHeader("Location", redirect);
            return;
        }
        delegate.onAuthenticationSuccess(request, response, authentication);
    }

    private static boolean isSafeLocalPath(String redirect) {
        return redirect != null && redirect.startsWith("/") && !redirect.startsWith("//")
                && redirect.matches("[A-Za-z0-9/._~?=&%+-]*");
    }
}
