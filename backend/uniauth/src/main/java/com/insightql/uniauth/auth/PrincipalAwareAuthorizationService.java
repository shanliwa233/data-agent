package com.insightql.uniauth.auth;

import java.util.ArrayList;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import org.springframework.lang.Nullable;
import org.springframework.security.oauth2.core.OAuth2AccessToken;
import org.springframework.security.oauth2.core.OAuth2RefreshToken;
import org.springframework.security.oauth2.core.endpoint.OAuth2ParameterNames;
import org.springframework.security.oauth2.core.oidc.OidcIdToken;
import org.springframework.security.oauth2.server.authorization.OAuth2Authorization;
import org.springframework.security.oauth2.server.authorization.OAuth2AuthorizationCode;
import org.springframework.security.oauth2.server.authorization.OAuth2AuthorizationService;
import org.springframework.security.oauth2.server.authorization.OAuth2TokenType;

/**
 * 进程内授权存储 + 「按主体」索引。
 *
 * <p>Spring Authorization Server 的 {@code OAuth2AuthorizationService} 只能按 id / token 查，
 * 没有「某个人名下的全部授权」这个维度；而浏览器登出要把该用户所有授权（access + refresh）
 * 一次吊销，只删某一份会让其余 refresh_token 继续可用。因此这里自持一份存储并补 principal 索引。
 *
 * <p>令牌查找语义与官方 InMemory 实现保持一致（access / refresh / code / id_token / state）。
 */
public class PrincipalAwareAuthorizationService implements OAuth2AuthorizationService {

    /** id_token 的令牌类型即 "id_token"，官方实现同样按这个字符串比对。 */
    private static final OAuth2TokenType ID_TOKEN = new OAuth2TokenType("id_token");

    private final Map<String, OAuth2Authorization> authorizations = new ConcurrentHashMap<>();
    private final Map<String, Set<String>> authorizationIdsByPrincipal = new ConcurrentHashMap<>();

    @Override
    public void save(OAuth2Authorization authorization) {
        authorizations.put(authorization.getId(), authorization);
        String principal = authorization.getPrincipalName();
        if (principal != null) {
            authorizationIdsByPrincipal
                    .computeIfAbsent(principal, key -> ConcurrentHashMap.newKeySet())
                    .add(authorization.getId());
        }
    }

    @Override
    public void remove(OAuth2Authorization authorization) {
        authorizations.remove(authorization.getId());
        String principal = authorization.getPrincipalName();
        Set<String> ids = principal == null ? null : authorizationIdsByPrincipal.get(principal);
        if (ids != null) {
            ids.remove(authorization.getId());
        }
    }

    @Override
    public OAuth2Authorization findById(String id) {
        return authorizations.get(id);
    }

    @Override
    public OAuth2Authorization findByToken(String token, @Nullable OAuth2TokenType tokenType) {
        for (OAuth2Authorization authorization : authorizations.values()) {
            if (hasToken(authorization, token, tokenType)) {
                return authorization;
            }
        }
        return null;
    }

    /**
     * 吊销该主体名下的全部授权，返回实际删掉的份数。
     *
     * <p>一次登录可能签发多份授权（浏览器标签页、小程序、多个客户端），登出必须全部覆盖。
     */
    public int removeByPrincipal(String principalName) {
        if (principalName == null) {
            return 0;
        }
        Set<String> ids = authorizationIdsByPrincipal.remove(principalName);
        if (ids == null || ids.isEmpty()) {
            return 0;
        }
        int removed = 0;
        for (String id : new ArrayList<>(ids)) {
            if (authorizations.remove(id) != null) {
                removed++;
            }
        }
        return removed;
    }

    private static boolean hasToken(OAuth2Authorization authorization, String token,
                                    @Nullable OAuth2TokenType tokenType) {
        if (tokenType == null) {
            return matchesState(authorization, token)
                    || matchesAccessToken(authorization, token)
                    || matchesRefreshToken(authorization, token)
                    || matchesCode(authorization, token)
                    || matchesIdToken(authorization, token);
        }
        if (OAuth2TokenType.ACCESS_TOKEN.equals(tokenType)) {
            return matchesAccessToken(authorization, token);
        }
        if (OAuth2TokenType.REFRESH_TOKEN.equals(tokenType)) {
            return matchesRefreshToken(authorization, token);
        }
        if (OAuth2ParameterNames.CODE.equals(tokenType.getValue())) {
            return matchesCode(authorization, token);
        }
        if (ID_TOKEN.equals(tokenType)) {
            return matchesIdToken(authorization, token);
        }
        return false;
    }

    private static boolean matchesAccessToken(OAuth2Authorization authorization, String token) {
        OAuth2Authorization.Token<OAuth2AccessToken> existing = authorization.getAccessToken();
        return existing != null && existing.getToken().getTokenValue().equals(token);
    }

    private static boolean matchesRefreshToken(OAuth2Authorization authorization, String token) {
        OAuth2Authorization.Token<OAuth2RefreshToken> existing = authorization.getRefreshToken();
        return existing != null && existing.getToken().getTokenValue().equals(token);
    }

    private static boolean matchesCode(OAuth2Authorization authorization, String token) {
        OAuth2Authorization.Token<OAuth2AuthorizationCode> existing =
                authorization.getToken(OAuth2AuthorizationCode.class);
        return existing != null && existing.getToken().getTokenValue().equals(token);
    }

    private static boolean matchesIdToken(OAuth2Authorization authorization, String token) {
        OAuth2Authorization.Token<OidcIdToken> existing = authorization.getToken(OidcIdToken.class);
        return existing != null && existing.getToken().getTokenValue().equals(token);
    }

    private static boolean matchesState(OAuth2Authorization authorization, String token) {
        return token.equals(authorization.getAttribute(OAuth2ParameterNames.STATE));
    }
}
