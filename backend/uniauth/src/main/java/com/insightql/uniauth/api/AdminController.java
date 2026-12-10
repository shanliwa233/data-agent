package com.insightql.uniauth.api;

import com.insightql.uniauth.admin.AdminRepository;
import com.insightql.uniauth.admin.AdminRepository.OrgRow;
import com.insightql.uniauth.admin.AdminRepository.PermissionRow;
import com.insightql.uniauth.admin.AdminRepository.RoleRow;
import com.insightql.uniauth.admin.AdminRepository.UserPage;
import com.insightql.uniauth.admin.AdminRepository.UserRow;
import com.insightql.uniauth.admin.AdminService;
import com.insightql.uniauth.auth.DbUserDetails;
import com.insightql.uniauth.policy.AuthzService;
import com.insightql.uniauth.policy.BatchCheckResult;
import java.util.ArrayList;
import java.util.List;
import org.springframework.security.core.Authentication;
import org.springframework.security.web.csrf.CsrfToken;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 认证管理台接口（docs/02 §11 用户 / 组织 / 角色）。
 *
 * <p>与管理台同源、走 Spring Session + 表单登录，不使用 access_token：
 * 管理动作的生命周期以浏览器会话为准，CSRF 保持开启（见 {@code DefaultSecurityConfig}）。
 * 所有接口内部再校验 {@code text2sql:admin}，仅「已登录」不等于「可管理」。
 */
@RestController
@RequestMapping("/api/v1/admin")
public class AdminController {

    private static final String APP_TEXT2SQL = "text2sql";

    private final AdminService adminService;
    private final AuthzService authzService;

    public AdminController(AdminService adminService, AuthzService authzService) {
        this.adminService = adminService;
        this.authzService = authzService;
    }

    /**
     * 当前登录人：管理台用它决定渲染范围。
     * 注入 {@link CsrfToken} 是刻意的——访问一次即可种下 XSRF-TOKEN Cookie，
     * 前端后续写请求从 Cookie 读值回填请求头，不把令牌存进 localStorage。
     */
    @GetMapping("/me")
    public MeView me(Authentication authentication, CsrfToken csrfToken) {
        String actor = authentication.getName();
        List<String> codes = adminService.permissionCodes();
        BatchCheckResult result = authzService.batchCheck(actor, APP_TEXT2SQL, codes);
        List<String> allowed = new ArrayList<>();
        for (int i = 0; i < codes.size(); i++) {
            if (Boolean.TRUE.equals(result.results().get(i))) {
                allowed.add(codes.get(i));
            }
        }
        String loginName = "";
        String displayName = "";
        String orgPath = "";
        if (authentication.getPrincipal() instanceof DbUserDetails details) {
            loginName = details.getLoginName();
            displayName = details.getDisplayName();
            orgPath = details.getOrgPath() == null ? "" : details.getOrgPath();
        }
        boolean admin = allowed.contains(AdminService.PERMISSION_ADMIN_CODE);
        return new MeView(actor, loginName, displayName, orgPath, allowed, admin,
                csrfToken.getHeaderName());
    }

    @GetMapping("/users")
    public UserPage users(@RequestParam(required = false) String keyword,
                          @RequestParam(required = false) Integer status,
                          @RequestParam(defaultValue = "1") int page,
                          @RequestParam(defaultValue = "20") int size,
                          Authentication authentication) {
        return adminService.listUsers(authentication.getName(), keyword, status, page, size);
    }

    /** 停用即吊销会话：状态与会话在同一事务里改，失败整体回滚。 */
    @PatchMapping("/users/{id}/status")
    public UserRow updateUserStatus(@PathVariable long id,
                                    @RequestBody UserStatusRequest request,
                                    Authentication authentication) {
        return adminService.updateUserStatus(authentication.getName(), id,
                request == null ? null : request.status(),
                request == null ? null : request.reason());
    }

    /** 建用户：身份 + 初始密码 + 主组织 + 初始角色，事务内完成。 */
    @PostMapping("/users")
    public UserRow createUser(@RequestBody UserCreateRequest request, Authentication authentication) {
        return adminService.createUser(authentication.getName(),
                request == null ? null : request.username(),
                request == null ? null : request.displayName(),
                request == null ? null : request.email(),
                request == null ? null : request.password(),
                request == null ? null : request.orgId(),
                request == null ? List.of() : request.roleIds());
    }

    /** 覆盖式授角色；空数组表示收回全部角色。 */
    @PutMapping("/users/{id}/roles")
    public UserRow updateUserRoles(@PathVariable long id,
                                   @RequestBody UserRolesRequest request,
                                   Authentication authentication) {
        return adminService.updateUserRoles(authentication.getName(), id,
                request == null ? List.of() : request.roleIds());
    }

    @GetMapping("/orgs")
    public List<OrgRow> orgs(Authentication authentication) {
        return adminService.listOrgs(authentication.getName());
    }

    @PostMapping("/orgs")
    public OrgRow createOrg(@RequestBody OrgCreateRequest request, Authentication authentication) {
        return adminService.createOrg(authentication.getName(), request.code(), request.name(),
                request.parentId(), request.sort());
    }

    @PatchMapping("/orgs/{id}")
    public OrgRow updateOrg(@PathVariable long id,
                            @RequestBody OrgUpdateRequest request,
                            Authentication authentication) {
        return adminService.updateOrg(authentication.getName(), id, request.name(), request.sort(),
                request.status(), request.parentId());
    }

    @GetMapping("/roles")
    public List<RoleRow> roles(Authentication authentication) {
        return adminService.listRoles(authentication.getName());
    }

    @GetMapping("/permissions")
    public List<PermissionRow> permissions(Authentication authentication) {
        return adminService.listPermissions(authentication.getName());
    }

    @PostMapping("/roles")
    public RoleRow createRole(@RequestBody RoleCreateRequest request, Authentication authentication) {
        return adminService.createRole(authentication.getName(), request.code(), request.name(),
                request.parentId(), request.scope(), request.status(), request.permissions());
    }

    @PatchMapping("/roles/{id}")
    public RoleRow updateRole(@PathVariable long id,
                              @RequestBody RoleUpdateRequest request,
                              Authentication authentication) {
        return adminService.updateRole(authentication.getName(), id, request.name(),
                request.parentId(), request.scope(), request.status(), request.permissions());
    }

    // ------------------------------------------------------------ 应用接入

    @GetMapping("/apps")
    public List<AdminRepository.AppItem> apps(Authentication authentication) {
        return adminService.listApps(authentication.getName());
    }

    @PatchMapping("/apps/{id}")
    public AdminRepository.AppItem updateApp(@PathVariable long id,
                                             @RequestBody AppUpdateRequest request,
                                             Authentication authentication) {
        return adminService.updateApp(authentication.getName(), id,
                request.redirectUris(), request.scopes(), request.tokenTtl(), request.status(),
                request.reason());
    }

    // ------------------------------------------------------------ 数据策略

    @GetMapping("/policies")
    public List<AdminRepository.PolicyItem> policies(Authentication authentication) {
        return adminService.listPolicies(authentication.getName());
    }

    @PostMapping("/policies/format")
    public FormatView formatPolicy(@RequestBody FormatRequest request,
                                   Authentication authentication) {
        return new FormatView(adminService.formatPolicy(authentication.getName(),
                request.condition()));
    }

    @PostMapping("/policies/simulate")
    public AdminService.Simulation simulatePolicy(@RequestBody SimulateRequest request,
                                                  Authentication authentication) {
        return adminService.simulatePolicy(authentication.getName(), request.sub(),
                request.datasource());
    }

    @GetMapping("/policies/conflicts")
    public List<AdminRepository.PolicyConflict> policyConflicts(Authentication authentication) {
        return adminService.detectPolicyConflicts(authentication.getName());
    }

    // ------------------------------------------------------------ 会话

    @GetMapping("/sessions")
    public AdminRepository.SessionPage sessions(@RequestParam(required = false) String keyword,
                                                @RequestParam(required = false) String state,
                                                @RequestParam(defaultValue = "1") int page,
                                                @RequestParam(defaultValue = "20") int size,
                                                Authentication authentication) {
        return adminService.listSessions(authentication.getName(), keyword, state, page, size);
    }

    /** 强制下线：只改 revoked_at，不删令牌；审计记 session.kick。 */
    @PostMapping("/sessions/{id}/revoke")
    public RevokeView revokeSession(@PathVariable String id,
                                    @RequestBody(required = false) RevokeRequest request,
                                    Authentication authentication) {
        int changed = adminService.revokeSession(authentication.getName(), id,
                request == null ? null : request.reason());
        return new RevokeView(changed);
    }

    @PostMapping("/sessions/revoke-all")
    public RevokeView revokeAllSessions(@RequestBody(required = false) RevokeRequest request,
                                        Authentication authentication) {
        int changed = adminService.revokeAllSessions(authentication.getName(),
                request == null ? null : request.reason());
        return new RevokeView(changed);
    }

    // ------------------------------------------------------------ 审计

    @GetMapping("/audit")
    public AdminRepository.AuditPage audit(@RequestParam(required = false) String keyword,
                                           @RequestParam(required = false) String event,
                                           @RequestParam(required = false) String result,
                                           @RequestParam(required = false) String from,
                                           @RequestParam(required = false) String to,
                                           @RequestParam(defaultValue = "1") int page,
                                           @RequestParam(defaultValue = "20") int size,
                                           Authentication authentication) {
        return adminService.listAudit(authentication.getName(), keyword, event, result, from, to,
                page, size);
    }

    @GetMapping("/audit/stats")
    public AdminService.AuditStats auditStats(Authentication authentication) {
        return adminService.auditStats(authentication.getName());
    }

    public record MeView(String sub, String loginName, String displayName, String orgPath,
                         List<String> permissions, boolean admin, String csrfHeaderName) {
    }

    public record RevokeRequest(String reason) {
    }

    public record RevokeView(int changed) {
    }

    public record UserStatusRequest(Integer status, String reason) {
    }

    public record UserCreateRequest(String username, String displayName, String email,
                                    String password, Long orgId, List<Long> roleIds) {
    }

    public record UserRolesRequest(List<Long> roleIds) {
    }

    public record OrgCreateRequest(String code, String name, Long parentId, Integer sort) {
    }

    public record OrgUpdateRequest(String name, Integer sort, Integer status, Long parentId) {
    }

    public record RoleCreateRequest(String code, String name, Long parentId, String scope,
                                    Integer status, List<String> permissions) {
    }

    public record RoleUpdateRequest(String name, Long parentId, String scope, Integer status,
                                    List<String> permissions) {
    }

    public record AppUpdateRequest(List<String> redirectUris, List<String> scopes,
                                   Integer tokenTtl, Integer status, String reason) {
    }

    public record FormatRequest(String condition) {
    }

    public record FormatView(String formatted) {
    }

    public record SimulateRequest(String sub, String datasource) {
    }
}
