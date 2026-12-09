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

    public AdminService(AdminRepository repository,
                        AuthzService authzService,
                        PolicyChangedNotifier notifier,
                        AuditEventWriter auditWriter) {
        this.repository = repository;
        this.authzService = authzService;
        this.notifier = notifier;
        this.auditWriter = auditWriter;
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
