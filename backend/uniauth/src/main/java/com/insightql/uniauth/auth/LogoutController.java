package com.insightql.uniauth.auth;

import com.insightql.uniauth.audit.AuditEventWriter;
import com.insightql.uniauth.common.ApiException;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.oauth2.server.authorization.OAuth2Authorization;
import org.springframework.security.oauth2.server.authorization.OAuth2AuthorizationService;
import org.springframework.security.oauth2.server.authorization.OAuth2TokenType;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestController;

/**
 * 单点登出：吊销该次授权签发的全部令牌（access + refresh），并写 token.revoke 审计。
 * 只接受已签发令牌调用，不接受 Cookie 会话代替。
 */
@RestController
public class LogoutController {

    private static final String BEARER_PREFIX = "Bearer ";

    private final OAuth2AuthorizationService authorizationService;
    private final AuditEventWriter auditWriter;

    public LogoutController(OAuth2AuthorizationService authorizationService, AuditEventWriter auditWriter) {
        this.authorizationService = authorizationService;
        this.auditWriter = auditWriter;
    }

    @PostMapping("/oauth/logout")
    public ResponseEntity<Void> logout(
            @RequestHeader(name = HttpHeaders.AUTHORIZATION, required = false) String authorization) {
        if (authorization == null || !authorization.startsWith(BEARER_PREFIX)) {
            throw new ApiException(HttpStatus.UNAUTHORIZED, "AUTH_REQUIRED", "缺少访问令牌");
        }
        String token = authorization.substring(BEARER_PREFIX.length());
        OAuth2Authorization found = authorizationService.findByToken(token, OAuth2TokenType.ACCESS_TOKEN);
        if (found == null) {
            throw new ApiException(HttpStatus.UNAUTHORIZED, "AUTH_REQUIRED", "令牌无效或已注销");
        }
        authorizationService.remove(found);
        auditWriter.write(found.getPrincipalName(), found.getRegisteredClientId(), "token.revoke",
                "session:" + found.getId(), "success", "USER_LOGOUT", null);
        return ResponseEntity.noContent().build();
    }
}
