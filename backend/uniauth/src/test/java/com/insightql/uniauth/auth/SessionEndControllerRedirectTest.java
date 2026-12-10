package com.insightql.uniauth.auth;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;
import org.springframework.security.oauth2.core.AuthorizationGrantType;
import org.springframework.security.oauth2.core.ClientAuthenticationMethod;
import org.springframework.security.oauth2.server.authorization.OAuth2Authorization;
import org.springframework.security.oauth2.server.authorization.client.RegisteredClient;

/**
 * 登出回跳白名单：只认 http/https + 精确 origin，非法输入一律回落，防止开放重定向。
 */
class SessionEndControllerRedirectTest {

    private static final String ALLOWED = "http://localhost:5173,http://localhost:5174";
    private static final String FALLBACK = "http://localhost:8081/login?logout";

    @Test
    void allowedOriginIsReturnedAsIs() {
        assertEquals("http://localhost:5173",
                SessionEndController.resolveRedirect("http://localhost:5173", ALLOWED, FALLBACK));
        // 带路径与参数也放行：回跳目标仍是同一 origin
        assertEquals("http://localhost:5174/dashboard?tab=1",
                SessionEndController.resolveRedirect("http://localhost:5174/dashboard?tab=1", ALLOWED, FALLBACK));
    }

    @Test
    void originMatchIsCaseInsensitive() {
        assertEquals("http://LOCALHOST:5173",
                SessionEndController.resolveRedirect("http://LOCALHOST:5173", ALLOWED, FALLBACK));
    }

    @Test
    void unknownOriginFallsBack() {
        assertEquals(FALLBACK,
                SessionEndController.resolveRedirect("http://evil.example.com", ALLOWED, FALLBACK));
        // 端口不同也算不同 origin
        assertEquals(FALLBACK,
                SessionEndController.resolveRedirect("http://localhost:9999", ALLOWED, FALLBACK));
    }

    @Test
    void nonHttpSchemeFallsBack() {
        assertEquals(FALLBACK,
                SessionEndController.resolveRedirect("javascript:alert(1)", ALLOWED, FALLBACK));
        assertEquals(FALLBACK,
                SessionEndController.resolveRedirect("//evil.example.com", ALLOWED, FALLBACK));
    }

    @Test
    void missingValueFallsBack() {
        assertEquals(FALLBACK, SessionEndController.resolveRedirect(null, ALLOWED, FALLBACK));
        assertEquals(FALLBACK, SessionEndController.resolveRedirect("  ", ALLOWED, FALLBACK));
    }

    @Test
    void removeByPrincipalDropsEveryAuthorizationOfThatSubject() {
        PrincipalAwareAuthorizationService service = new PrincipalAwareAuthorizationService();
        service.save(authorization("auth-1", "sub_10001"));
        service.save(authorization("auth-2", "sub_10001"));
        service.save(authorization("auth-3", "sub_10002"));

        assertEquals(2, service.removeByPrincipal("sub_10001"));

        assertEquals(0, service.removeByPrincipal("sub_10001"));
        assertTrue(service.findById("auth-3") != null);
    }

    private static OAuth2Authorization authorization(String id, String principal) {
        RegisteredClient client = RegisteredClient.withId("insightql_web")
                .clientId("insightql_web")
                .clientAuthenticationMethod(ClientAuthenticationMethod.CLIENT_SECRET_BASIC)
                .authorizationGrantType(AuthorizationGrantType.AUTHORIZATION_CODE)
                .redirectUri("http://localhost:8080/oauth/callback")
                .build();
        return OAuth2Authorization.withRegisteredClient(client)
                .id(id)
                .principalName(principal)
                .authorizationGrantType(AuthorizationGrantType.AUTHORIZATION_CODE)
                .build();
    }
}
