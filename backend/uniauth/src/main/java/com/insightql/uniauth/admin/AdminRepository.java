package com.insightql.uniauth.admin;

import java.sql.ResultSet;
import java.util.ArrayList;
import java.util.List;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.stereotype.Repository;

/**
 * 管理台读模型与写入（docs/02 §11 用户 / 组织 / 角色三页）。
 *
 * <p>管理台以「按条件筛选 + 聚合列」为主，注解 SQL 里拼动态条件可读性差，
 * 这里用 JdbcTemplate + 显式 RowMapper；事务边界在 {@link AdminService}。
 * 只操作 uniauth 库，不碰业务库。
 */
@Repository
public class AdminRepository {

    private static final String USER_COLUMNS = """
            SELECT u.id, u.sub, u.username, u.display_name, u.email, u.status, u.mfa_enabled,
                   to_char(u.last_login_at AT TIME ZONE 'Asia/Shanghai', 'YYYY-MM-DD HH24:MI') AS last_login,
                   o.name AS org_name,
                   o.path AS org_path,
                   COALESCE(string_agg(DISTINCT r.name, '、'), '') AS role_names
            FROM uniauth."user" u
            LEFT JOIN uniauth.user_org uo ON uo.user_id = u.id AND uo.is_primary
            LEFT JOIN uniauth.org o ON o.id = uo.org_id
            LEFT JOIN uniauth.user_role ur ON ur.user_id = u.id
            LEFT JOIN uniauth.role r ON r.id = ur.role_id
            """;

    private final JdbcTemplate jdbc;

    public AdminRepository(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    // ---------------------------------------------------------------- 用户

    /** 分页查用户：keyword 命中登录名 / 姓名 / 主体 ID，status 为空表示不限。 */
    public UserPage searchUsers(String keyword, Integer status, int page, int size) {
        StringBuilder where = new StringBuilder(" WHERE 1 = 1");
        List<Object> args = new ArrayList<>();
        appendUserFilters(where, args, keyword, status);

        Long total = jdbc.queryForObject(
                "SELECT count(*) FROM uniauth.\"user\" u" + where, Long.class, args.toArray());
        args.add(size);
        args.add((long) (page - 1) * size);
        List<UserRow> items = jdbc.query(
                USER_COLUMNS + where + " GROUP BY u.id, o.name, o.path ORDER BY u.id LIMIT ? OFFSET ?",
                USER_MAPPER, args.toArray());
        return new UserPage(total == null ? 0 : total, items);
    }

    public UserRow findUser(long id) {
        List<UserRow> rows = jdbc.query(
                USER_COLUMNS + " WHERE u.id = ? GROUP BY u.id, o.name, o.path", USER_MAPPER, id);
        return rows.isEmpty() ? null : rows.get(0);
    }

    public int updateUserStatus(long id, int status) {
        return jdbc.update("UPDATE uniauth.\"user\" SET status = ? WHERE id = ?", status, id);
    }

    /** 停用即吊销该用户全部未吊销会话（强制下线只改 revoked_at）。 */
    public int revokeSessions(long userId) {
        return jdbc.update(
                "UPDATE uniauth.session SET revoked_at = now() WHERE user_id = ? AND revoked_at IS NULL",
                userId);
    }

    private static void appendUserFilters(StringBuilder where, List<Object> args,
                                          String keyword, Integer status) {
        if (keyword != null && !keyword.isBlank()) {
            where.append(" AND (u.username ILIKE ? OR u.display_name ILIKE ? OR u.sub ILIKE ?)");
            String like = "%" + keyword.trim() + "%";
            args.add(like);
            args.add(like);
            args.add(like);
        }
        if (status != null) {
            where.append(" AND u.status = ?");
            args.add(status);
        }
    }

    private static final RowMapper<UserRow> USER_MAPPER = (ResultSet rs, int rowNum) -> new UserRow(
            rs.getLong("id"),
            rs.getString("sub"),
            rs.getString("username"),
            rs.getString("display_name"),
            rs.getString("email"),
            rs.getInt("status"),
            rs.getBoolean("mfa_enabled"),
            rs.getString("last_login"),
            rs.getString("org_name"),
            rs.getString("org_path"),
            splitRoleNames(rs.getString("role_names")));

    private static List<String> splitRoleNames(String joined) {
        if (joined == null || joined.isBlank()) {
            return List.of();
        }
        String[] parts = joined.split("、");
        List<String> roles = new ArrayList<>(parts.length);
        for (String part : parts) {
            if (!part.isBlank()) {
                roles.add(part);
            }
        }
        return roles;
    }

    // ---------------------------------------------------------------- 组织

    public List<OrgRow> listOrgs() {
        return jdbc.query("""
                SELECT o.id, o.parent_id, o.code, o.name, o.path, o.level, o.sort, o.status,
                       (SELECT count(*) FROM uniauth.user_org uo WHERE uo.org_id = o.id) AS user_count
                FROM uniauth.org o
                ORDER BY o.path
                """, ORG_MAPPER);
    }

    public OrgRow findOrg(long id) {
        List<OrgRow> rows = jdbc.query("""
                SELECT o.id, o.parent_id, o.code, o.name, o.path, o.level, o.sort, o.status,
                       (SELECT count(*) FROM uniauth.user_org uo WHERE uo.org_id = o.id) AS user_count
                FROM uniauth.org o
                WHERE o.id = ?
                """, ORG_MAPPER, id);
        return rows.isEmpty() ? null : rows.get(0);
    }

    /** 先插临时 path（'/'）再回写真实 path：path 依赖自增 ID，无法一条语句算出来。 */
    public long insertOrg(Long parentId, String code, String name, int sort) {
        Long id = jdbc.queryForObject("""
                INSERT INTO uniauth.org (parent_id, code, name, path, level, sort)
                VALUES (?, ?, ?, '/', 1, ?)
                RETURNING id
                """, Long.class, parentId, code, name, sort);
        return id == null ? 0 : id;
    }

    public void updateOrgFields(long id, String name, Integer sort, Integer status) {
        StringBuilder sql = new StringBuilder("UPDATE uniauth.org SET");
        List<Object> args = new ArrayList<>();
        if (name != null) {
            sql.append(" name = ?,");
            args.add(name);
        }
        if (sort != null) {
            sql.append(" sort = ?,");
            args.add(sort);
        }
        if (status != null) {
            sql.append(" status = ?,");
            args.add(status);
        }
        if (args.isEmpty()) {
            return;
        }
        sql.setLength(sql.length() - 1);
        sql.append(" WHERE id = ?");
        args.add(id);
        jdbc.update(sql.toString(), args.toArray());
    }

    public void updateOrgPath(long id, String path, int level) {
        jdbc.update("UPDATE uniauth.org SET path = ?, level = ? WHERE id = ?", path, level, id);
    }

    /** 移动时根节点的 parent_id 也要改；子树内节点的 parent_id 不变。 */
    public void updateOrgParent(long id, Long parentId) {
        jdbc.update("UPDATE uniauth.org SET parent_id = ? WHERE id = ?", parentId, id);
    }

    /**
     * 移动子树：整棵子树一次性重写 path 前缀并平移 level。
     * 只改前缀段，子树内部相对结构不变。
     */
    public int moveSubtree(String oldPath, String newPath, int oldLevel, int newLevel) {
        return jdbc.update("""
                UPDATE uniauth.org
                SET path = ? || substr(path, length(?) + 1),
                    level = level - ? + ?
                WHERE path LIKE ? || '%'
                """, newPath, oldPath, oldLevel, newLevel, oldPath);
    }

    private static final RowMapper<OrgRow> ORG_MAPPER = (ResultSet rs, int rowNum) -> new OrgRow(
            rs.getLong("id"),
            (Long) rs.getObject("parent_id", Long.class),
            rs.getString("code"),
            rs.getString("name"),
            rs.getString("path"),
            rs.getInt("level"),
            rs.getInt("sort"),
            rs.getInt("status"),
            rs.getLong("user_count"));

    // ---------------------------------------------------------------- 角色

    public List<RoleRow> listRoles(String app) {
        return jdbc.query("""
                SELECT r.id, r.code, r.name, r.parent_id, r.scope, r.status,
                       COALESCE((
                           SELECT string_agg(DISTINCT p.code, ',' ORDER BY p.code)
                           FROM uniauth.role_permission rp
                           JOIN uniauth.app_permission p ON p.id = rp.permission_id
                           JOIN uniauth.app a ON a.id = p.app_id
                           WHERE rp.role_id = r.id AND a.code = ?
                       ), '') AS permissions,
                       (SELECT count(*) FROM uniauth.user_role ur WHERE ur.role_id = r.id) AS user_count
                FROM uniauth.role r
                ORDER BY r.id
                """, ROLE_MAPPER, app);
    }

    public RoleRow findRole(long id, String app) {
        List<RoleRow> rows = jdbc.query("""
                SELECT r.id, r.code, r.name, r.parent_id, r.scope, r.status,
                       COALESCE((
                           SELECT string_agg(DISTINCT p.code, ',' ORDER BY p.code)
                           FROM uniauth.role_permission rp
                           JOIN uniauth.app_permission p ON p.id = rp.permission_id
                           JOIN uniauth.app a ON a.id = p.app_id
                           WHERE rp.role_id = r.id AND a.code = ?
                       ), '') AS permissions,
                       (SELECT count(*) FROM uniauth.user_role ur WHERE ur.role_id = r.id) AS user_count
                FROM uniauth.role r
                WHERE r.id = ?
                """, ROLE_MAPPER, app, id);
        return rows.isEmpty() ? null : rows.get(0);
    }

    public long insertRole(String code, String name, Long parentId, String scope, int status) {
        Long id = jdbc.queryForObject("""
                INSERT INTO uniauth.role (code, name, parent_id, scope, status)
                VALUES (?, ?, ?, ?, ?)
                RETURNING id
                """, Long.class, code, name, parentId, scope, status);
        return id == null ? 0 : id;
    }

    public void updateRoleFields(long id, String name, Long parentId, boolean clearParent,
                                 String scope, Integer status) {
        StringBuilder sql = new StringBuilder("UPDATE uniauth.role SET");
        List<Object> args = new ArrayList<>();
        if (name != null) {
            sql.append(" name = ?,");
            args.add(name);
        }
        if (parentId != null || clearParent) {
            sql.append(" parent_id = ?,");
            args.add(parentId);
        }
        if (scope != null) {
            sql.append(" scope = ?,");
            args.add(scope);
        }
        if (status != null) {
            sql.append(" status = ?,");
            args.add(status);
        }
        if (args.isEmpty()) {
            return;
        }
        sql.setLength(sql.length() - 1);
        sql.append(" WHERE id = ?");
        args.add(id);
        jdbc.update(sql.toString(), args.toArray());
    }

    public void clearRolePermissions(long roleId) {
        jdbc.update("DELETE FROM uniauth.role_permission WHERE role_id = ?", roleId);
    }

    /** 授予单个权限点；返回 0 说明该编码不属于本应用（由调用方判成 422）。 */
    public int grantPermission(long roleId, String app, String permissionCode) {
        return jdbc.update("""
                INSERT INTO uniauth.role_permission (role_id, permission_id)
                SELECT ?, p.id
                FROM uniauth.app_permission p
                JOIN uniauth.app a ON a.id = p.app_id
                WHERE a.code = ? AND p.code = ?
                ON CONFLICT DO NOTHING
                """, roleId, app, permissionCode);
    }

    public List<PermissionRow> listPermissions(String app) {
        return jdbc.query("""
                SELECT p.code, p.name, COALESCE(p.description, '') AS description
                FROM uniauth.app_permission p
                JOIN uniauth.app a ON a.id = p.app_id
                WHERE a.code = ?
                ORDER BY p.code
                """, (ResultSet rs, int rowNum) -> new PermissionRow(
                        rs.getString("code"), rs.getString("name"), rs.getString("description")), app);
    }

    // ---------------------------------------------------------------- 应用

    public List<AppItem> listApps() {
        return jdbc.query("""
                SELECT id, code, name, client_id, redirect_uris, scopes, token_ttl, status,
                       to_char(created_at AT TIME ZONE 'Asia/Shanghai', 'YYYY-MM-DD HH24:MI') AS created
                FROM uniauth.app
                ORDER BY id
                """, (ResultSet rs, int rowNum) -> new AppItem(
                        rs.getLong("id"), rs.getString("code"), rs.getString("name"),
                        rs.getString("client_id"),
                        (String[]) rs.getArray("redirect_uris").getArray(),
                        (String[]) rs.getArray("scopes").getArray(),
                        rs.getInt("token_ttl"), rs.getInt("status"), rs.getString("created")));
    }

    public AppItem findApp(long id) {
        List<AppItem> rows = jdbc.query("""
                SELECT id, code, name, client_id, redirect_uris, scopes, token_ttl, status,
                       to_char(created_at AT TIME ZONE 'Asia/Shanghai', 'YYYY-MM-DD HH24:MI') AS created
                FROM uniauth.app WHERE id = ?
                """, (ResultSet rs, int rowNum) -> new AppItem(
                        rs.getLong("id"), rs.getString("code"), rs.getString("name"),
                        rs.getString("client_id"),
                        (String[]) rs.getArray("redirect_uris").getArray(),
                        (String[]) rs.getArray("scopes").getArray(),
                        rs.getInt("token_ttl"), rs.getInt("status"), rs.getString("created")), id);
        return rows.isEmpty() ? null : rows.get(0);
    }

    public int updateApp(long id, String[] redirectUris, String[] scopes, int tokenTtl, int status) {
        return jdbc.update("""
                UPDATE uniauth.app
                SET redirect_uris = CAST(? AS text[]),
                    scopes = CAST(? AS text[]),
                    token_ttl = ?,
                    status = ?
                WHERE id = ?
                """, toPgArray(redirectUris), toPgArray(scopes), tokenTtl, status, id);
    }

    /** 显式转 PG 数组字面量：避免驱动版本差异导致 setArray 类型推断失败。 */
    static String toPgArray(String[] values) {
        StringBuilder builder = new StringBuilder("{");
        for (int i = 0; i < values.length; i++) {
            if (i > 0) {
                builder.append(',');
            }
            builder.append('"').append(values[i].replace("\\", "\\\\").replace("\"", "\\\""))
                    .append('"');
        }
        return builder.append('}').toString();
    }

    // ---------------------------------------------------------------- 策略

    public List<PolicyItem> listPolicies() {
        return jdbc.query("""
                SELECT id, name, subject_type, subject_id, resource, effect, condition,
                       mask_columns::text AS mask_columns, priority, status,
                       to_char(updated_at AT TIME ZONE 'Asia/Shanghai', 'YYYY-MM-DD HH24:MI') AS updated
                FROM uniauth.policy
                WHERE status = 1
                ORDER BY priority DESC, id
                """, POLICY_MAPPER);
    }

    private static final RowMapper<PolicyItem> POLICY_MAPPER = (ResultSet rs, int rowNum) ->
            new PolicyItem(
                    rs.getLong("id"), rs.getString("name"), rs.getString("subject_type"),
                    rs.getString("subject_id"), rs.getString("resource"), rs.getString("effect"),
                    rs.getString("condition"), rs.getString("mask_columns"),
                    rs.getInt("priority"), rs.getInt("status"), rs.getString("updated"));

    private static final RowMapper<RoleRow> ROLE_MAPPER = (ResultSet rs, int rowNum) -> new RoleRow(
            rs.getLong("id"),
            rs.getString("code"),
            rs.getString("name"),
            (Long) rs.getObject("parent_id", Long.class),
            rs.getString("scope"),
            rs.getInt("status"),
            splitPermissions(rs.getString("permissions")),
            rs.getLong("user_count"));

    private static List<String> splitPermissions(String joined) {
        if (joined == null || joined.isBlank()) {
            return List.of();
        }
        List<String> codes = new ArrayList<>();
        for (String code : joined.split(",")) {
            if (!code.isBlank()) {
                codes.add(code);
            }
        }
        return codes;
    }

    // ---------------------------------------------------------------- 行类型

    public record UserPage(long total, List<UserRow> items) {
    }

    public record UserRow(long id, String sub, String username, String displayName, String email,
                          int status, boolean mfaEnabled, String lastLoginAt, String orgName,
                          String orgPath, List<String> roleNames) {
    }

    public record OrgRow(long id, Long parentId, String code, String name, String path, int level,
                         int sort, int status, long userCount) {
    }

    public record RoleRow(long id, String code, String name, Long parentId, String scope, int status,
                          List<String> permissions, long userCount) {
    }

    public record PermissionRow(String code, String name, String description) {
    }

    /** 应用视图：不含 client_secret_hash，页面不需要也不允许读到哈希。 */
    public record AppItem(long id, String code, String name, String clientId,
                          String[] redirectUris, String[] scopes, int tokenTtl, int status,
                          String createdAt) {
    }

    public record PolicyItem(long id, String name, String subjectType, String subjectId,
                             String resource, String effect, String condition, String maskColumns,
                             int priority, int status, String updatedAt) {
    }

    public record PolicyConflict(String severity, String rule, long leftId, long rightId,
                                 String message) {
    }
}
