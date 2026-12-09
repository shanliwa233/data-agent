package com.insightql.uniauth.auth;

import com.insightql.uniauth.audit.AuditEventWriter;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import org.springframework.security.authentication.LockedException;
import org.springframework.security.core.AuthenticationException;
import org.springframework.security.web.authentication.AuthenticationFailureHandler;
import org.springframework.security.web.authentication.SimpleUrlAuthenticationFailureHandler;
import org.springframework.stereotype.Component;

/**
 * 登录失败：写 login.failed（原因码，不记录密码与令牌），再跳回登录页提示。
 */
@Component
public class AuditedLoginFailureHandler implements AuthenticationFailureHandler {

    private final AuditEventWriter auditWriter;
    private final LoginAttemptService attempts;
    private final AuthenticationFailureHandler delegate = new SimpleUrlAuthenticationFailureHandler("/login?error");

    public AuditedLoginFailureHandler(AuditEventWriter auditWriter, LoginAttemptService attempts) {
        this.auditWriter = auditWriter;
        this.attempts = attempts;
    }

    @Override
    public void onAuthenticationFailure(HttpServletRequest request, HttpServletResponse response,
                                        AuthenticationException exception) throws IOException, ServletException {
        String username = request.getParameter("username");
        if (username != null && !(exception instanceof LockedException)) {
            attempts.onFailure(username);
        }
        String reason = exception instanceof LockedException ? "ACCOUNT_LOCKED" : "BAD_CREDENTIALS";
        String object = username == null ? null : "login:" + username;
        auditWriter.write(null, "uniauth", "login.failed", object, "fail", reason, null);
        delegate.onAuthenticationFailure(request, response, exception);
    }
}
