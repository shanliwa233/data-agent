package com.insightql.uniauth.config;

import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.NoSuchAlgorithmException;
import java.security.interfaces.RSAPrivateKey;
import java.security.interfaces.RSAPublicKey;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import com.insightql.uniauth.auth.DbUserDetails;
import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jose.jwk.source.ImmutableJWKSet;
import com.nimbusds.jose.jwk.source.JWKSource;
import com.nimbusds.jose.proc.SecurityContext;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.web.servlet.FilterRegistrationBean;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.http.MediaType;
import org.springframework.security.config.Customizer;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.core.Authentication;
import org.springframework.security.oauth2.core.OAuth2AccessToken;
import org.springframework.security.oauth2.core.oidc.OidcUserInfo;
import org.springframework.security.oauth2.core.oidc.endpoint.OidcParameterNames;
import org.springframework.security.oauth2.jwt.JwtDecoder;
import org.springframework.security.oauth2.server.authorization.InMemoryOAuth2AuthorizationConsentService;
import org.springframework.security.oauth2.server.authorization.InMemoryOAuth2AuthorizationService;
import org.springframework.security.oauth2.server.authorization.OAuth2Authorization;
import org.springframework.security.oauth2.server.authorization.OAuth2AuthorizationConsentService;
import org.springframework.security.oauth2.server.authorization.OAuth2AuthorizationService;
import org.springframework.security.oauth2.server.authorization.OAuth2TokenType;
import org.springframework.security.oauth2.server.authorization.config.annotation.web.configuration.OAuth2AuthorizationServerConfiguration;
import org.springframework.security.oauth2.server.authorization.config.annotation.web.configurers.OAuth2AuthorizationServerConfigurer;
import org.springframework.security.oauth2.server.authorization.settings.AuthorizationServerSettings;
import org.springframework.security.oauth2.server.authorization.token.JwtEncodingContext;
import org.springframework.security.oauth2.server.authorization.token.OAuth2TokenCustomizer;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.authentication.LoginUrlAuthenticationEntryPoint;
import org.springframework.security.web.util.matcher.MediaTypeRequestMatcher;
import org.springframework.security.web.util.matcher.RequestMatcher;

/**
 * OIDC / OAuth 2.1 端点：/oauth/authorize、/oauth/token、/oauth/introspect、/oauth/revoke、
 * /oauth/userinfo、/.well-known/jwks.json；PKCE 与 refresh 轮换由客户端注册配置强制。
 */
@Configuration
public class AuthorizationServerConfig {

    @Bean
    @Order(1)
    public SecurityFilterChain authorizationServerSecurityFilterChain(HttpSecurity http) throws Exception {
        OAuth2AuthorizationServerConfigurer authorizationServerConfigurer =
                new OAuth2AuthorizationServerConfigurer();
        RequestMatcher endpointsMatcher = authorizationServerConfigurer.getEndpointsMatcher();

        http
                .securityMatcher(endpointsMatcher)
                .authorizeHttpRequests(authorize -> authorize.anyRequest().authenticated())
                .csrf(csrf -> csrf.ignoringRequestMatchers(endpointsMatcher))
                .exceptionHandling(exceptions -> exceptions.defaultAuthenticationEntryPointFor(
                        new LoginUrlAuthenticationEntryPoint("/login"), new MediaTypeRequestMatcher(MediaType.TEXT_HTML)))
                .oauth2ResourceServer(resourceServer -> resourceServer.jwt(Customizer.withDefaults()))
                .apply(authorizationServerConfigurer);

        // SAS 1.5 起 OIDC 需显式开启，否则带 openid scope 的请求会被拒绝。
        authorizationServerConfigurer.oidc(oidc -> oidc.userInfoEndpoint(userInfo -> userInfo
                .userInfoMapper(context -> {
                    OAuth2Authorization authorization = context.getAuthorization();
                    if (authorization == null) {
                        return null;
                    }
                    OAuth2Authorization.Token<OAuth2AccessToken> accessToken =
                            authorization.getAccessToken();
                    if (accessToken == null) {
                        return null;
                    }
                    Map<String, Object> claims = accessToken.getClaims();
                    Map<String, Object> claimsOut = new LinkedHashMap<>();
                    claimsOut.put("sub", authorization.getPrincipalName());
                    copyClaim(claims, claimsOut, "name");
                    copyClaim(claims, claimsOut, "org_path");
                    return new OidcUserInfo(claimsOut);
                })));
        return http.build();
    }

    /**
     * 容器级前置过滤器：只拦 /oauth/authorize，必须在 Spring Security 授权端点之前执行。
     * 排在 TraceIdFilter 之后，保证错误响应能带同一个 trace_id。
     */
    @Bean
    public FilterRegistrationBean<PkceRequiredFilter> pkceRequiredFilterRegistration() {
        FilterRegistrationBean<PkceRequiredFilter> registration = new FilterRegistrationBean<>(new PkceRequiredFilter());
        registration.addUrlPatterns("/oauth/authorize");
        registration.setOrder(Ordered.HIGHEST_PRECEDENCE + 1);
        return registration;
    }

    @Bean
    public OAuth2AuthorizationService authorizationService() {
        // W1 用进程内授权存储：refresh 轮换在单实例内可验证；会话表持久化与多实例放在 W4 收尾。
        return new InMemoryOAuth2AuthorizationService();
    }

    @Bean
    public OAuth2AuthorizationConsentService authorizationConsentService() {
        return new InMemoryOAuth2AuthorizationConsentService();
    }

    @Bean
    public AuthorizationServerSettings authorizationServerSettings(@Value("${uniauth.issuer}") String issuer) {
        return AuthorizationServerSettings.builder()
                .issuer(issuer)
                .authorizationEndpoint("/oauth/authorize")
                .tokenEndpoint("/oauth/token")
                .tokenIntrospectionEndpoint("/oauth/introspect")
                .tokenRevocationEndpoint("/oauth/revoke")
                .jwkSetEndpoint("/.well-known/jwks.json")
                .oidcUserInfoEndpoint("/oauth/userinfo")
                .build();
    }

    @Bean
    public JWKSource<SecurityContext> jwkSource() throws NoSuchAlgorithmException {
        KeyPairGenerator generator = KeyPairGenerator.getInstance("RSA");
        generator.initialize(2048);
        KeyPair keyPair = generator.generateKeyPair();
        RSAPublicKey publicKey = (RSAPublicKey) keyPair.getPublic();
        RSAPrivateKey privateKey = (RSAPrivateKey) keyPair.getPrivate();
        RSAKey rsaKey = new RSAKey.Builder(publicKey)
                .privateKey(privateKey)
                .keyID(UUID.randomUUID().toString())
                .build();
        return new ImmutableJWKSet<>(new JWKSet(rsaKey));
    }

    @Bean
    public JwtDecoder jwtDecoder(JWKSource<SecurityContext> jwkSource) {
        return OAuth2AuthorizationServerConfiguration.jwtDecoder(jwkSource);
    }

    /**
     * 令牌声明：id_token 带 name / org_path 供 userinfo 返回；access_token 带 app 与 sid（会话追踪）。
     * 不写入任何业务数据，认证中心只发身份与授权结果。
     */
    @Bean
    public OAuth2TokenCustomizer<JwtEncodingContext> jwtCustomizer() {
        return context -> {
            Authentication principal = context.getPrincipal();
            if (principal == null || !(principal.getPrincipal() instanceof DbUserDetails details)) {
                return;
            }
            if (OidcParameterNames.ID_TOKEN.equals(context.getTokenType().getValue())) {
                context.getClaims().claim("name", details.getDisplayName());
                context.getClaims().claim("org_path", details.getOrgPath());
            }
            if (OAuth2TokenType.ACCESS_TOKEN.equals(context.getTokenType())) {
                // docs/03 §3.1 网关校验 aud=text2sql：授权应用 Id 即应用编码。
                context.getClaims().audience(List.of(context.getRegisteredClient().getId()));
                context.getClaims().claim("name", details.getDisplayName());
                context.getClaims().claim("org_path", details.getOrgPath());
            }
            if (context.getAuthorization() != null) {
                context.getClaims().claim("sid", context.getAuthorization().getId());
            }
            context.getClaims().claim("app", context.getRegisteredClient().getClientId());
        };
    }

    private static void copyClaim(Map<String, Object> source, Map<String, Object> target, String key) {
        Object value = source.get(key);
        if (value != null) {
            target.put(key, value);
        }
    }
}
