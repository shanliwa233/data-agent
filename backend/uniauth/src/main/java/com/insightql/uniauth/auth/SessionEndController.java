package com.insightql.uniauth.auth;

import com.insightql.uniauth.audit.AuditEventWriter;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpSession;
import java.net.URI;
import java.util.Locale;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 浏览器单点登出：结束认证中心自己的 HttpSession，并吊销该主体名下的全部授权。
 *
 * <p>为什么需要它：{@code POST /oauth/logout} 只接受已签发令牌（由业务后端服务端调用），
 * 天然带不上浏览器 Cookie，所以它只能吊销令牌、动不了 SSO 会话。会话还在的话，
 * 业务系统再点「企业账号登录」会被 {@code /oauth/authorize} 静默放行——看起来像「退出无效」。
 * 因此业务前端在拿到 204 之后要整页跳到这里，由浏览器带着 Cookie 完成真正的登出。
 *
 * <p>回跳地址只认白名单里的 origin（精确匹配），避免变成开放重定向。
 */
@RestController
public class SessionEndController {

    private final AuditEventWriter auditWriter;
    private final PrincipalAwareAuthorizationService authorizations;
    private final String allowedRedirects;
    private final String fallbackRedirect;

    public SessionEndController(
            AuditEventWriter auditWriter,
            PrincipalAwareAuthorizationService authorizations,
            @Value("${uniauth.logout.allowed-redirects}") String allowedRedirects,
            @Value("${uniauth.issuer}") String issuer) {
        this.auditWriter = auditWriter;
        this.authorizations = authorizations;
        this.allowedRedirects = allowedRedirects;
        this.fallbackRedirect = issuer + "/login?logout";
    }

    @GetMapping("/oauth/end-session")
    public ResponseEntity<Void> endSession(
            @RequestParam(name = "post_logout_redirect_uri", required = false) String postLogoutRedirectUri,
            HttpServletRequest request) {

        HttpSession session = request.getSession(false);
        String sessionId = session == null ? null : session.getId();
        String subject = currentSubject(SecurityContextHolder.getContext().getAuthentication());

        if (session != null) {
            // 先清会话再审计：即使审计写失败，也不该让一个「点了退出」的会话继续活着。
            session.invalidate();
        }
        SecurityContextHolder.clearContext();

        if (subject != null) {
            int revoked = authorizations.removeByPrincipal(subject);
            auditWriter.write(subject, null, "session.logout",
                    "session:" + (sessionId == null ? "unknown" : sessionId),
                    "success", "USER_LOGOUT revoked=" + revoked, null);
        }

        String target = resolveRedirect(postLogoutRedirectUri, allowedRedirects, fallbackRedirect);
        return ResponseEntity.status(HttpStatus.FOUND).location(URI.create(target)).build();
    }

    /** 会话里的主体即登录用户；未登录（会话已过期）时返回 null，只做回跳。 */
    private static String currentSubject(Authentication authentication) {
        if (authentication == null || !authentication.isAuthenticated()) {
            return null;
        }
        Object principal = authentication.getPrincipal();
        if (principal instanceof DbUserDetails details) {
            return details.getUsername();
        }
        String name = authentication.getName();
        return name == null || "anonymousUser".equals(name) ? null : name;
    }

    /**
     * 回跳地址校验：只接受 http/https，且 origin 必须与白名单中某一项完全一致（大小写不敏感）。
     * 非法或缺失一律回落到认证中心自己的登录页，不做「猜测修正」。
     */
    static String resolveRedirect(String requested, String allowedCsv, String fallback) {
        if (requested == null || requested.isBlank() || allowedCsv == null) {
            return fallback;
        }
        URI uri;
        try {
            uri = URI.create(requested.trim());
        } catch (IllegalArgumentException e) {
            return fallback;
        }
        String scheme = uri.getScheme();
        String authority = uri.getRawAuthority();
        if (scheme == null || authority == null) {
            return fallback;
        }
        if (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme)) {
            return fallback;
        }
        String origin = scheme.toLowerCase(Locale.ROOT) + "://" + authority.toLowerCase(Locale.ROOT);
        for (String allowed : allowedCsv.split(",")) {
            if (allowed.isBlank()) {
                continue;
            }
            if (origin.equals(allowed.trim().toLowerCase(Locale.ROOT))) {
                return requested.trim();
            }
        }
        return fallback;
    }
}
