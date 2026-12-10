package com.insightql.uniauth.admin;

import com.insightql.uniauth.admin.AdminRepository.OrgRow;
import com.insightql.uniauth.admin.AdminRepository.PermissionRow;
import com.insightql.uniauth.admin.AdminRepository.RoleRow;
import com.insightql.uniauth.admin.AdminRepository.UserPage;
import com.insightql.uniauth.admin.AdminRepository.UserRow;
import com.insightql.uniauth.audit.AuditEventWriter;
import com.insightql.uniauth.common.ApiException;
import com.insightql.uniauth.policy.AuthzService;
import com.insightql.uniauth.policy.PolicyChangedNotifier;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Objects;
import java.util.Set;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 认证管理台服务（docs/02 §11）：用户停用、组织树维护、角色权限配置。
 *
 * <p>三条硬约束：
 * 1. 所有入口先校验 {@code text2sql:admin}，管理台不是「登录即可」；
 * 2. 停用用户在**同一事务**里吊销全部会话，避免「已停用但令牌还能用」；
 * 3. 组织移动必须整棵子树重写 path，并且拒绝把节点挂到自己的后代下（成环即数据灾难）。
 */
@Service
public class AdminService {

    /** 管理台入口权限点：用户 / 组织 / 角色三页共用。 */
    public static final String PERMISSION_ADMIN_CODE = "text2sql:admin";

    private static final String APP = "text2sql";
    private static final String PERMISSION_ADMIN = PERMISSION_ADMIN_CODE;
    private static final int MAX_PAGE_SIZE = 100;
    private static final int MAX_TREE_DEPTH = 32;

    private final AdminRepository repository;
    private final AuthzService authzService;
    private final PolicyChangedNotifier notifier;
    private final AuditEventWriter auditWriter;
    private final PasswordEncoder passwordEncoder;

    public AdminService(AdminRepository repository,
                        AuthzService authzService,
                        PolicyChangedNotifier notifier,
                        AuditEventWriter auditWriter,
                        PasswordEncoder passwordEncoder) {
        this.repository = repository;
        this.authzService = authzService;
        this.notifier = notifier;
        this.auditWriter = auditWriter;
        this.passwordEncoder = passwordEncoder;
    }

    public void requireAdmin(String actor) {
        if (actor == null || actor.isBlank()
                || !authzService.hasPermission(actor, APP, PERMISSION_ADMIN)) {
            throw new ApiException(HttpStatus.FORBIDDEN, "AUTHZ_DENIED", "缺少权限点 " + PERMISSION_ADMIN);
        }
    }

    // ---------------------------------------------------------------- 用户

    public UserPage listUsers(String actor, String keyword, Integer status, int page, int size) {
        requireAdmin(actor);
        int safePage = Math.max(page, 1);
        int safeSize = Math.min(Math.max(size, 1), MAX_PAGE_SIZE);
        return repository.searchUsers(keyword, status, safePage, safeSize);
    }

    /**
     * 启用 / 停用用户。停用与吊销会话同事务：先改状态再吊销，
     * 中途失败整体回滚，不会留下「状态停用、会话还在」的中间态。
     */
    @Transactional
    public UserRow updateUserStatus(String actor, long userId, Integer status, String reason) {
        requireAdmin(actor);
        if (status == null || (status != 0 && status != 1)) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "status 只能是 0 或 1");
        }
        UserRow user = repository.findUser(userId);
        if (user == null) {
            throw new ApiException(HttpStatus.NOT_FOUND, "NOT_FOUND", "用户不存在");
        }
        if (Objects.equals(user.status(), status)) {
            return user;
        }
        repository.updateUserStatus(userId, status);
        int revoked = 0;
        if (status == 0) {
            revoked = repository.revokeSessions(userId);
        }
        auditWriter.write(actor, APP, status == 0 ? "user.disable" : "user.enable",
                user.sub(), "success",
                reason == null || reason.isBlank() ? null : truncate(reason, 60), null);
        if (revoked > 0) {
            auditWriter.write(actor, APP, "session.kick", user.sub(), "success",
                    "吊销 " + revoked + " 个会话", null);
        }
        return repository.findUser(userId);
    }

    /**
     * 建用户：身份、密码、主组织、初始角色一次事务完成，失败不留半个人。
     * sub 由主键生成（sub_ + 10000 + id），与种子账号保持同一命名空间。
     */
    @Transactional
    public UserRow createUser(String actor, String username, String displayName, String email,
                              String password, Long orgId, List<Long> roleIds) {
        requireAdmin(actor);
        String login = requireText(username, "登录名", 64);
        String name = requireText(displayName, "姓名", 64);
        String mail = email == null || email.isBlank() ? null : requireText(email, "邮箱", 128);
        String secret = requireText(password, "初始密码", 128);
        if (secret.length() < 8) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "初始密码至少 8 位");
        }
        if (orgId == null) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "必须选择主组织");
        }
        List<Long> roles = distinctIds(roleIds);
        if (repository.countActiveRoles(roles) != roles.size()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "角色不存在或已停用");
        }
        if (repository.findOrg(orgId) == null) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "组织不存在");
        }
        long id = repository.nextUserId();
        String sub = "sub_" + (10000 + id);
        try {
            repository.insertUser(id, sub, login, name, mail);
        } catch (DuplicateKeyException exception) {
            throw new ApiException(HttpStatus.CONFLICT, "DUPLICATE", "登录名或主体 ID 已存在");
        }
        repository.insertCredential(id, passwordEncoder.encode(secret));
        repository.bindPrimaryOrg(id, orgId);
        repository.grantRoles(id, orgId, roles, actor);
        auditWriter.write(actor, APP, "user.created", sub, "success",
                "初始角色 " + roles.size() + " 个", null);
        return repository.findUser(id);
    }

    /** 覆盖式授角色：先删后插，空的 roleIds 表示收回全部角色。 */
    @Transactional
    public UserRow updateUserRoles(String actor, long userId, List<Long> roleIds) {
        requireAdmin(actor);
        UserRow user = repository.findUser(userId);
        if (user == null) {
            throw new ApiException(HttpStatus.NOT_FOUND, "NOT_FOUND", "用户不存在");
        }
        Long orgId = repository.findPrimaryOrgId(userId);
        if (orgId == null) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "用户没有主组织，无法授角色");
        }
        List<Long> roles = distinctIds(roleIds);
        if (repository.countActiveRoles(roles) != roles.size()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "角色不存在或已停用");
        }
        repository.deleteUserRoles(userId);
        repository.grantRoles(userId, orgId, roles, actor);
        auditWriter.write(actor, APP, "role.changed", user.sub(), "success",
                "角色 " + roles.size() + " 个", null);
        notifier.notifyPolicyChanged(APP, null);
        return repository.findUser(userId);
    }

    private static List<Long> distinctIds(List<Long> ids) {
        if (ids == null || ids.isEmpty()) {
            return List.of();
        }
        Set<Long> distinct = new LinkedHashSet<>();
        for (Long id : ids) {
            if (id != null) {
                distinct.add(id);
            }
        }
        return new ArrayList<>(distinct);
    }

    // ---------------------------------------------------------------- 组织

    public List<OrgRow> listOrgs(String actor) {
        requireAdmin(actor);
        return repository.listOrgs();
    }

    @Transactional
    public OrgRow createOrg(String actor, String code, String name, Long parentId, Integer sort) {
        requireAdmin(actor);
        String safeCode = requireText(code, "组织编码", 32);
        String safeName = requireText(name, "组织名称", 64);
        int safeSort = sort == null ? 0 : sort;
        OrgRow parent = parentOf(parentId);
        long id;
        try {
            id = repository.insertOrg(parent == null ? null : parent.id(), safeCode, safeName, safeSort);
        } catch (DuplicateKeyException exception) {
            throw new ApiException(HttpStatus.CONFLICT, "INVALID_ARGUMENT", "组织编码已存在：" + safeCode);
        }
        String path = parent == null ? "/" + id + "/" : parent.path() + id + "/";
        int level = parent == null ? 1 : parent.level() + 1;
        repository.updateOrgPath(id, path, level);
        auditWriter.write(actor, APP, "org.update", "org:" + safeCode, "success",
                "新建，path=" + path, null);
        return repository.findOrg(id);
    }

    /**
     * 改组织：名称 / 排序 / 状态可单独改；parent_id 变化则移动子树。
     * 传入 parent_id 为 0 表示提到根节点（前端「根组织」选项）。
     */
    @Transactional
    public OrgRow updateOrg(String actor, long id, String name, Integer sort, Integer status,
                            Long parentId) {
        requireAdmin(actor);
        OrgRow node = repository.findOrg(id);
        if (node == null) {
            throw new ApiException(HttpStatus.NOT_FOUND, "NOT_FOUND", "组织不存在");
        }
        if (status != null && status != 0 && status != 1) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "status 只能是 0 或 1");
        }
        String safeName = name == null ? null : requireText(name, "组织名称", 64);
        repository.updateOrgFields(id, safeName, sort, status);

        if (parentId != null) {
            Long targetParent = parentId == 0 ? null : parentId;
            OrgRow parent = parentOf(targetParent);
            if (parent != null && (parent.id() == id || parent.path().startsWith(node.path()))) {
                throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT",
                        "不能把组织移动到它自己或它的下级组织");
            }
            String newPath = parent == null ? "/" + id + "/" : parent.path() + id + "/";
            int newLevel = parent == null ? 1 : parent.level() + 1;
            if (!newPath.equals(node.path())) {
                repository.updateOrgParent(id, targetParent);
                repository.moveSubtree(node.path(), newPath, node.level(), newLevel);
                auditWriter.write(actor, APP, "org.update", "org:" + node.code(), "success",
                        "移动 " + node.path() + " → " + newPath, null);
                // 组织 path 决定数据范围，移动后必须让平台清权限缓存
                notifier.notifyPolicyChanged(APP, null);
            }
        }
        if (safeName != null || status != null) {
            auditWriter.write(actor, APP, "org.update", "org:" + node.code(), "success",
                    safeName == null ? "状态=" + status : "重命名为 " + safeName, null);
        }
        return repository.findOrg(id);
    }

    private OrgRow parentOf(Long parentId) {
        if (parentId == null) {
            return null;
        }
        if (parentId <= 0) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "parent_id 不合法");
        }
        OrgRow parent = repository.findOrg(parentId);
        if (parent == null) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "上级组织不存在");
        }
        return parent;
    }

    // ---------------------------------------------------------------- 角色

    public List<RoleRow> listRoles(String actor) {
        requireAdmin(actor);
        return repository.listRoles(APP);
    }

    public List<PermissionRow> listPermissions(String actor) {
        requireAdmin(actor);
        return repository.listPermissions(APP);
    }

    /** 权限点编码全集：只读、无权限门槛，供 /admin/me 计算自己有哪些点（不泄露他人）。 */
    public List<String> permissionCodes() {
        return repository.listPermissions(APP).stream().map(PermissionRow::code).toList();
    }

    @Transactional
    public RoleRow createRole(String actor, String code, String name, Long parentId, String scope,
                              Integer status, List<String> permissions) {
        requireAdmin(actor);
        String safeCode = requireText(code, "角色编码", 32);
        String safeName = requireText(name, "角色名称", 64);
        String safeScope = normalizeScope(scope);
        int safeStatus = status == null ? 1 : status;
        Long targetParent = parentId != null && parentId == 0 ? null : parentId;
        checkParent(null, targetParent);
        long id;
        try {
            id = repository.insertRole(safeCode, safeName, targetParent, safeScope, safeStatus);
        } catch (DuplicateKeyException exception) {
            throw new ApiException(HttpStatus.CONFLICT, "INVALID_ARGUMENT", "角色编码已存在：" + safeCode);
        }
        replacePermissions(id, permissions);
        auditWriter.write(actor, APP, "role.changed", "role:" + safeCode, "success",
                "新建角色，权限点 " + countOf(permissions) + " 个", null);
        notifier.notifyPolicyChanged(APP, null);
        return repository.findRole(id, APP);
    }

    /**
     * 改角色：字段与权限点一次性替换。权限点集合是「全量覆盖」语义，
     * 前端勾选后整份提交，避免增量接口出现「删了又加」的竞态。
     */
    @Transactional
    public RoleRow updateRole(String actor, long id, String name, Long parentId, String scope,
                              Integer status, List<String> permissions) {
        requireAdmin(actor);
        RoleRow role = repository.findRole(id, APP);
        if (role == null) {
            throw new ApiException(HttpStatus.NOT_FOUND, "NOT_FOUND", "角色不存在");
        }
        if (status != null && status != 0 && status != 1) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "status 只能是 0 或 1");
        }
        boolean parentChanged = parentId != null && !Objects.equals(parentId, role.parentId());
        if (parentChanged) {
            checkParent(id, parentId);
        }
        // parent_id = 0 表示提到顶层（清空继承），与「不改」的 null 区分开
        Long targetParent = parentId != null && parentId == 0 ? null : parentId;
        boolean clearParent = parentId != null && parentId == 0;
        String safeName = name == null ? null : requireText(name, "角色名称", 64);
        String safeScope = scope == null ? null : normalizeScope(scope);
        repository.updateRoleFields(id, safeName, targetParent, clearParent, safeScope, status);
        if (permissions != null) {
            replacePermissions(id, permissions);
        }
        auditWriter.write(actor, APP, "role.changed", "role:" + role.code(), "success",
                permissions == null ? "更新基本信息" : "权限点 " + countOf(permissions) + " 个", null);
        notifier.notifyPolicyChanged(APP, null);
        return repository.findRole(id, APP);
    }

    /** 全量替换权限点：先清后插，未知编码（不属于 text2sql）直接 422 回滚整笔事务。 */
    private void replacePermissions(long roleId, List<String> permissions) {
        if (permissions == null) {
            return;
        }
        Set<String> unique = new LinkedHashSet<>();
        for (String code : permissions) {
            if (code != null && !code.isBlank()) {
                unique.add(code.trim());
            }
        }
        repository.clearRolePermissions(roleId);
        List<String> unknown = new ArrayList<>();
        for (String code : unique) {
            if (repository.grantPermission(roleId, APP, code) == 0) {
                unknown.add(code);
            }
        }
        if (!unknown.isEmpty()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT",
                    "权限点不存在或不属于 " + APP + "：" + String.join("、", unknown));
        }
    }

    /** 父角色校验：必须存在，且不能形成环（沿父链上溯到顶）。 */
    private void checkParent(Long roleId, Long parentId) {
        if (parentId == null) {
            return;
        }
        Long current = parentId;
        for (int depth = 0; depth < MAX_TREE_DEPTH; depth++) {
            if (current == null) {
                return;
            }
            if (current.equals(roleId)) {
                throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT",
                        "角色继承不能形成环");
            }
            RoleRow parent = repository.findRole(current, APP);
            if (parent == null) {
                throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "上级角色不存在");
            }
            current = parent.parentId();
        }
        throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "角色继承层级过深");
    }

    // ---------------------------------------------------------------- 应用

    /** 应用接入页：只读列表，client_secret 哈希不出库。 */
    public List<AdminRepository.AppItem> listApps(String actor) {
        requireAdmin(actor);
        return repository.listApps();
    }

    /**
     * 修改回调白名单 / scope / TTL / 状态。
     *
     * <p>回调必须精确匹配：只接受 http(s) 绝对地址，禁止通配符与片段；
     * scope 只允许 OIDC 标准四项，避免业务自定义 scope 被平台误信。
     */
    @Transactional
    public AdminRepository.AppItem updateApp(String actor, long id, List<String> redirectUris,
                                             List<String> scopes, Integer tokenTtl, Integer status,
                                             String reason) {
        requireAdmin(actor);
        AdminRepository.AppItem before = repository.findApp(id);
        if (before == null) {
            throw new ApiException(HttpStatus.NOT_FOUND, "NOT_FOUND", "应用不存在");
        }
        List<String> safeUris = requireRedirects(redirectUris);
        List<String> safeScopes = requireScopes(scopes);
        int ttl = tokenTtl == null ? before.tokenTtl() : tokenTtl;
        if (ttl < 300 || ttl > 86_400) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT",
                    "token_ttl 必须在 300 ~ 86400 秒之间");
        }
        int safeStatus = status == null ? before.status() : status;
        if (safeStatus != 0 && safeStatus != 1) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "status 只能是 0 或 1");
        }
        repository.updateApp(id, safeUris.toArray(String[]::new), safeScopes.toArray(String[]::new),
                ttl, safeStatus);
        AdminRepository.AppItem after = repository.findApp(id);
        auditWriter.write(actor, APP, "app.scope.change", "app:" + before.code(), "success",
                "redirect " + before.redirectUris().length + "→" + safeUris.size()
                        + "；scopes " + String.join(",", before.scopes())
                        + "→" + String.join(",", safeScopes)
                        + "；ttl " + before.tokenTtl() + "→" + ttl
                        + (reason == null || reason.isBlank() ? "" : "；原因：" + truncate(reason, 60)),
                null);
        return after;
    }

    // ---------------------------------------------------------------- 策略

    public List<AdminRepository.PolicyItem> listPolicies(String actor) {
        requireAdmin(actor);
        return repository.listPolicies();
    }

    public String formatPolicy(String actor, String condition) {
        requireAdmin(actor);
        if (condition == null || condition.length() > 2000) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT",
                    "条件表达式为空或超过 2000 字符");
        }
        return PolicyFormatter.format(condition);
    }

    /**
     * 模拟器：按当前生效策略重算某数据源的可见范围（不读缓存、不执行 SQL）。
     * 输出与 `/api/v1/data-scope` 同构，便于对照线上结果。
     */
    public Simulation simulatePolicy(String actor, String sub, String datasource) {
        requireAdmin(actor);
        if (sub == null || sub.isBlank() || datasource == null || datasource.isBlank()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT",
                    "subject 与 datasource 都不能为空");
        }
        List<AdminRepository.PolicyItem> items = repository.listPolicies();
        List<com.insightql.uniauth.policy.PolicyRow> rows = new ArrayList<>();
        for (AdminRepository.PolicyItem item : items) {
            rows.add(toPolicyRow(item));
        }
        com.insightql.uniauth.policy.DataScopeResult result =
                com.insightql.uniauth.policy.PolicyEvaluator.evaluate(datasource.trim(), rows);
        return new Simulation(result.tables(), result.denyTables(), result.rowFilter(),
                result.denyColumns(), result.maskColumns(), result.policyHash(), items.size());
    }

    /** 冲突检测：同主体同资源上 allow / deny 并存时给出可解释的告警。 */
    public List<AdminRepository.PolicyConflict> detectPolicyConflicts(String actor) {
        requireAdmin(actor);
        List<AdminRepository.PolicyItem> items = repository.listPolicies();
        List<AdminRepository.PolicyConflict> conflicts = new ArrayList<>();
        for (int i = 0; i < items.size(); i++) {
            for (int j = i + 1; j < items.size(); j++) {
                AdminRepository.PolicyItem left = items.get(i);
                AdminRepository.PolicyItem right = items.get(j);
                if (!sameSubject(left, right) || !sameResource(left, right)
                        || left.effect().equalsIgnoreCase(right.effect())) {
                    continue;
                }
                AdminRepository.PolicyItem allow = "deny".equalsIgnoreCase(left.effect()) ? right : left;
                AdminRepository.PolicyItem deny = allow == left ? right : left;
                String severity;
                String rule;
                if (deny.priority() > allow.priority()) {
                    severity = "medium";
                    rule = "deny_overrides_allow";
                } else if (deny.priority() == allow.priority()) {
                    severity = "high";
                    rule = "same_priority_allow_deny";
                } else {
                    severity = "low";
                    rule = "allow_has_higher_priority_but_deny_wins";
                }
                conflicts.add(new AdminRepository.PolicyConflict(
                        severity, rule, allow.id(), deny.id(),
                        "「" + allow.name() + "」(allow, p" + allow.priority() + ") 与「"
                                + deny.name() + "」(deny, p" + deny.priority() + ") 作用于同一主体与资源"));
            }
        }
        return conflicts;
    }

    // ---------------------------------------------------------------- 会话与审计

    /** 在线会话列表；`state` 为空等价 all，页面默认 online。 */
    public AdminRepository.SessionPage listSessions(String actor, String keyword, String state,
                                                    int page, int size) {
        requireAdmin(actor);
        int safePage = Math.max(page, 1);
        int safeSize = Math.min(Math.max(size, 1), MAX_PAGE_SIZE);
        String safeState = state == null ? "all" : state.trim().toLowerCase();
        if (!safeState.equals("all") && !safeState.equals("online") && !safeState.equals("revoked")) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT",
                    "state 只能是 online / revoked / all");
        }
        return repository.searchSessions(keyword, safeState, safePage, safeSize);
    }

    /** 强制下线单个会话：只改 revoked_at，令牌本身不删，便于取证与回溯。 */
    @Transactional
    public int revokeSession(String actor, String sessionId, String reason) {
        requireAdmin(actor);
        if (sessionId == null || sessionId.isBlank() || sessionId.length() > 32) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "会话 ID 不合法");
        }
        int changed = repository.revokeSession(sessionId.trim());
        if (changed == 0) {
            throw new ApiException(HttpStatus.NOT_FOUND, "NOT_FOUND", "会话不存在或已下线");
        }
        auditWriter.write(actor, APP, "session.kick", "session:" + sessionId.trim(), "success",
                reason == null || reason.isBlank() ? "管理台强制下线" : truncate(reason, 60), null);
        return changed;
    }

    /** 全部下线：一次事务内吊销所有在线会话，并记一条汇总审计。 */
    @Transactional
    public int revokeAllSessions(String actor, String reason) {
        requireAdmin(actor);
        int changed = repository.revokeAllSessions();
        auditWriter.write(actor, APP, "session.kick", "session:all", "success",
                "批量下线 " + changed + " 个会话"
                        + (reason == null || reason.isBlank() ? "" : "；原因：" + truncate(reason, 60)),
                null);
        return changed;
    }

    public AdminRepository.AuditPage listAudit(String actor, String keyword, String event,
                                               String result, String from, String to,
                                               int page, int size) {
        requireAdmin(actor);
        int safePage = Math.max(page, 1);
        int safeSize = Math.min(Math.max(size, 1), MAX_PAGE_SIZE);
        return repository.searchAudit(keyword, event, result, from, to, safePage, safeSize);
    }

    /**
     * 审计页 KPI 与哈希链校验。
     *
     * <p>口径：认证侧审计是**同步写入**（与业务同事务），没有 outbox，因此「积压」恒为 0；
     * 平台侧 `data.query` 的 outbox 积压与每日对账在 InsightQL 侧（`t2sql_audit_outbox_pending`
     * / `t2sql_audit_reconcile_diff`），管理台不跨库读取，只在这里注明来源。
     */
    public AuditStats auditStats(String actor) {
        requireAdmin(actor);
        AdminRepository.ChainCheck chain = repository.verifyChain(5000);
        return new AuditStats(repository.countAuditToday(), repository.countAuditTotal(), chain,
                "sync", 0);
    }

    public record AuditStats(long todayCount, long total, AdminRepository.ChainCheck chain,
                             String writeMode, long pending) {
    }

    private static boolean sameSubject(AdminRepository.PolicyItem left,
                                       AdminRepository.PolicyItem right) {
        if (!left.subjectType().equalsIgnoreCase(right.subjectType())) {
            return false;
        }
        return left.subjectId().equalsIgnoreCase(right.subjectId())
                || "*".equals(left.subjectId()) || "*".equals(right.subjectId());
    }

    private static boolean sameResource(AdminRepository.PolicyItem left,
                                        AdminRepository.PolicyItem right) {
        String a = left.resource().toLowerCase();
        String b = right.resource().toLowerCase();
        if (a.equals(b)) {
            return true;
        }
        return (a.endsWith(".*") && b.startsWith(a.substring(0, a.length() - 1)))
                || (b.endsWith(".*") && a.startsWith(b.substring(0, b.length() - 1)));
    }

    private static com.insightql.uniauth.policy.PolicyRow toPolicyRow(
            AdminRepository.PolicyItem item) {
        com.insightql.uniauth.policy.PolicyRow row = new com.insightql.uniauth.policy.PolicyRow();
        row.setId(item.id());
        row.setName(item.name());
        row.setSubjectType(item.subjectType());
        row.setSubjectId(item.subjectId());
        row.setResource(item.resource());
        row.setEffect(item.effect());
        row.setCondition(item.condition());
        row.setMaskColumns(item.maskColumns());
        row.setPriority(item.priority());
        row.setStatus(item.status());
        row.setUpdatedAt(item.updatedAt());
        return row;
    }

    private static List<String> requireRedirects(List<String> redirectUris) {
        if (redirectUris == null || redirectUris.isEmpty()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "回调白名单不能为空");
        }
        if (redirectUris.size() > 10) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "回调地址最多 10 个");
        }
        List<String> safe = new ArrayList<>();
        for (String raw : redirectUris) {
            String uri = raw == null ? "" : raw.trim();
            boolean allowed = uri.startsWith("https://") || uri.startsWith("http://localhost")
                    || uri.startsWith("http://127.0.0.1");
            if (!allowed || uri.contains("*") || uri.contains("#")) {
                throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT",
                        "回调地址必须是 https 或本机 http，且不允许通配符/片段：" + uri);
            }
            if (!safe.contains(uri)) {
                safe.add(uri);
            }
        }
        return safe;
    }

    private static List<String> requireScopes(List<String> scopes) {
        List<String> allowed = List.of("openid", "profile", "email", "offline_access");
        if (scopes == null || scopes.isEmpty()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "scope 不能为空");
        }
        List<String> safe = new ArrayList<>();
        for (String scope : scopes) {
            String value = scope == null ? "" : scope.trim();
            if (!allowed.contains(value)) {
                throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT",
                        "不支持的 scope：" + value);
            }
            if (!safe.contains(value)) {
                safe.add(value);
            }
        }
        return safe;
    }

    public record Simulation(List<String> tables, List<String> denyTables, String rowFilter,
                             List<String> denyColumns, java.util.Map<String, String> maskColumns,
                             String policyHash, int activePolicies) {
    }

    // ---------------------------------------------------------------- 工具

    private static String normalizeScope(String scope) {
        String safe = scope == null || scope.isBlank() ? "global" : scope.trim();
        if (!"global".equals(safe) && !"org".equals(safe)) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "scope 只能是 global 或 org");
        }
        return safe;
    }

    private static String requireText(String value, String field, int maxLength) {
        String safe = value == null ? "" : value.trim();
        if (safe.isEmpty()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", field + "不能为空");
        }
        if (safe.length() > maxLength) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT",
                    field + "长度不能超过 " + maxLength + " 个字符");
        }
        return safe;
    }

    private static int countOf(List<String> permissions) {
        return permissions == null ? 0 : permissions.size();
    }

    private static String truncate(String value, int maxLength) {
        return value.length() <= maxLength ? value : value.substring(0, maxLength);
    }
}
