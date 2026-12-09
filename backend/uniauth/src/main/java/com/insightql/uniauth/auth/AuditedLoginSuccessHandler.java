package com.insightql.uniauth.auth;

import com.insightql.uniauth.audit.AuditEventWriter;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import org.springframework.security.core.Authentication;
import org.springframework.security.web.authentication.AuthenticationSuccessHandler;
import org.springframework.security.web.authentication.SavedRequestAwareAuthenticationSuccessHandler;
import org.springframework.stereotype.Component;

/**
 * 登录成功：先写 login.success 审计（失败则登录失败，审计不可丢），再按 saved request 跳回业务。
 */
@Component
public class AuditedLoginSuccessHandler implements AuthenticationSuccessHandler {

    private final AuditEventWriter auditWriter;
    private final AuthenticationSuccessHandler delegate = new SavedRequestAwareAuthenticationSuccessHandler();

    public AuditedLoginSuccessHandler(AuditEventWriter auditWriter) {
        this.auditWriter = auditWriter;
    }

    @Override
    public void onAuthenticationSuccess(HttpServletRequest request, HttpServletResponse response,
                                       Authentication authentication) throws IOException, ServletException {
        String subject = authentication.getName();
        auditWriter.write(subject, "uniauth", "login.success", "user:" + subject, "success", null, null);
        delegate.onAuthenticationSuccess(request, response, authentication);
    }
}
