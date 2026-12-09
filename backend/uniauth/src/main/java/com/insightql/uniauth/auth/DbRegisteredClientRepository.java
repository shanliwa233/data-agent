package com.insightql.uniauth.auth;

import com.insightql.uniauth.identity.AppRow;
import com.insightql.uniauth.identity.IdentityMapper;
import java.time.Duration;
import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.security.oauth2.core.AuthorizationGrantType;
import org.springframework.security.oauth2.core.ClientAuthenticationMethod;
import org.springframework.security.oauth2.server.authorization.client.RegisteredClient;
import org.springframework.security.oauth2.server.authorization.client.RegisteredClientRepository;
import org.springframework.security.oauth2.server.authorization.settings.ClientSettings;
import org.springframework.security.oauth2.server.authorization.settings.TokenSettings;
import org.springframework.stereotype.Component;

/**
 * 客户端注册表：数据源是 uniauth.app（Flyway 种子），运行时只读；
 * PKCE 强制、回调精确匹配、refresh 不重用（轮换）都在这里定死。
 */
@Component
public class DbRegisteredClientRepository implements RegisteredClientRepository {

    private static final Logger LOG = LoggerFactory.getLogger(DbRegisteredClientRepository.class);

    private final IdentityMapper mapper;
    private final ConcurrentHashMap<String, RegisteredClient> cache = new ConcurrentHashMap<>();

    public DbRegisteredClientRepository(IdentityMapper mapper) {
        this.mapper = mapper;
    }

    @Override
    public void save(RegisteredClient registeredClient) {
        throw new UnsupportedOperationException("客户端注册由 Flyway 种子维护，不支持运行时写入");
    }

    @Override
    public RegisteredClient findById(String id) {
        return cache.values().stream().filter(client -> client.getId().equals(id)).findFirst().orElse(null);
    }

    @Override
    public RegisteredClient findByClientId(String clientId) {
        RegisteredClient cached = cache.get(clientId);
        if (cached != null) {
            return cached;
        }
        RegisteredClient client = toRegisteredClient(mapper.findAppByClientId(clientId));
        if (client == null) {
            LOG.warn("client_not_found client_id={}", clientId);
            return null;
        }
        cache.put(clientId, client);
        return client;
    }

    private static RegisteredClient toRegisteredClient(AppRow app) {
        if (app == null) {
            return null;
        }
        int ttl = app.getTokenTtl() == null ? 1800 : app.getTokenTtl();
        Set<String> scopes = new LinkedHashSet<>();
        scopes.add("openid");
        scopes.addAll(Arrays.asList(app.getScopes()));

        RegisteredClient.Builder builder = RegisteredClient.withId(app.getCode())
                .clientId(app.getClientId())
                .clientSecret(app.getClientSecretHash())
                .clientAuthenticationMethod(ClientAuthenticationMethod.CLIENT_SECRET_BASIC)
                .clientAuthenticationMethod(ClientAuthenticationMethod.CLIENT_SECRET_POST)
                .authorizationGrantType(AuthorizationGrantType.AUTHORIZATION_CODE)
                .authorizationGrantType(AuthorizationGrantType.REFRESH_TOKEN)
                .clientSettings(ClientSettings.builder()
                        .requireProofKey(true)
                        .requireAuthorizationConsent(false)
                        .build())
                .tokenSettings(TokenSettings.builder()
                        .accessTokenTimeToLive(Duration.ofSeconds(ttl))
                        .refreshTokenTimeToLive(Duration.ofHours(8))
                        .reuseRefreshTokens(false)
                        .build());
        for (String redirectUri : app.getRedirectUris()) {
            builder.redirectUri(redirectUri);
        }
        for (String scope : scopes) {
            builder.scope(scope);
        }
        return builder.build();
    }
}
