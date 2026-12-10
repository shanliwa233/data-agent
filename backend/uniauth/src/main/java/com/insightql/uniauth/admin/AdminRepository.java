package com.insightql.uniauth.admin;

import com.insightql.uniauth.audit.AuditHasher;
import java.sql.ResultSet;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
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
                   COALESCE(string_agg(DISTINCT r.name, '、'), '') AS role_names,
                   COALESCE(string_agg(DISTINCT r.id::text, ','), '') AS role_ids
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

    /** 预取主键生成 sub，避免先插入占位值再回写。 */
    public long nextUserId() {
        Long id = jdbc.queryForObject("SELECT nextval('uniauth.user_id_seq')", Long.class);
        return id == null ? 0 : id;
    }

    public void insertUser(long id, String sub, String username, String displayName, String email) {
        jdbc.update("""
                INSERT INTO uniauth."user" (id, sub, username, display_name, email, status, mfa_enabled)
                VALUES (?, ?, ?, ?, ?, 1, false)
                """, id, sub, username, displayName, email);
    }

    public void insertCredential(long userId, String passwordHash) {
        jdbc.update("INSERT INTO uniauth.credential (user_id, password_hash) VALUES (?, ?)",
                userId, passwordHash);
    }

    public void bindPrimaryOrg(long userId, long orgId) {
        jdbc.update("INSERT INTO uniauth.user_org (user_id, org_id, is_primary) VALUES (?, ?, true)",
                userId, orgId);
    }

    public Long findPrimaryOrgId(long userId) {
        List<Long> rows = jdbc.queryForList(
                "SELECT org_id FROM uniauth.user_org WHERE user_id = ? AND is_primary LIMIT 1",
                Long.class, userId);
        return rows.isEmpty() ? null : rows.get(0);
    }

    public int countActiveRoles(List<Long> roleIds) {
        if (roleIds == null || roleIds.isEmpty()) {
            return 0;
        }
        String placeholders = String.join(",", java.util.Collections.nCopies(roleIds.size(), "?"));
        Integer count = jdbc.queryForObject(
                "SELECT count(*) FROM uniauth.role WHERE status = 1 AND id IN (" + placeholders + ")",
                Integer.class, roleIds.toArray());
        return count == null ? 0 : count;
    }

    public void deleteUserRoles(long userId) {
        jdbc.update("DELETE FROM uniauth.user_role WHERE user_id = ?", userId);
    }

    public void grantRoles(long userId, long orgId, List<Long> roleIds, String grantedBy) {
        if (roleIds == null) {
            return;
        }
        for (Long roleId : roleIds) {
            jdbc.update("""
                    INSERT INTO uniauth.user_role (user_id, role_id, org_id, granted_by)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT DO NOTHING
                    """, userId, roleId, orgId, grantedBy);
        }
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
            splitRoleNames(rs.getString("role_names")),
            splitRoleIds(rs.getString("role_ids")));

    private static List<Long> splitRoleIds(String joined) {
        if (joined == null || joined.isBlank()) {
            return List.of();
        }
        List<Long> ids = new ArrayList<>();
        for (String part : joined.split(",")) {
            if (!part.isBlank()) {
                ids.add(Long.parseLong(part.trim()));
            }
        }
        return ids;
    }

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

    // ---------------------------------------------------------------- 会话

    /** 在线判定统一口径：未吊销且未过期；三处（统计 / 列表 / 批量下线）必须一致。 */
    private static final String ONLINE_SESSION = " s.revoked_at IS NULL AND s.expires_at > now() ";

    private static final String SESSION_FROM = """
            FROM uniauth.session s
            JOIN uniauth."user" u ON u.id = s.user_id
            JOIN uniauth.app a ON a.id = s.app_id
            """;

    /** 分页查会话：keyword 命中姓名 / 登录名 / IP，state 取 online / revoked / all。 */
    public SessionPage searchSessions(String keyword, String state, int page, int size) {
        StringBuilder where = new StringBuilder(" WHERE 1=1");
        List<Object> args = new ArrayList<>();
        if (keyword != null && !keyword.isBlank()) {
            where.append(" AND (u.display_name ILIKE ? OR u.username ILIKE ? OR s.ip::text LIKE ?)");
            String like = "%" + keyword.trim() + "%";
            args.add(like);
            args.add(like);
            args.add(like);
        }
        if ("online".equals(state)) {
            where.append(" AND ").append(ONLINE_SESSION);
        } else if ("revoked".equals(state)) {
            where.append(" AND s.revoked_at IS NOT NULL");
        }
        Long total = jdbc.queryForObject(
                "SELECT count(*) " + SESSION_FROM + where, Long.class, args.toArray());
        List<Object> pageArgs = new ArrayList<>(args);
        pageArgs.add(size);
        pageArgs.add((long) (page - 1) * size);
        List<SessionRow> items = jdbc.query("""
                        SELECT s.id, u.sub, u.display_name, a.name AS app_name, s.device,
                               s.ip::text AS ip, s.ua,
                               to_char(s.issued_at AT TIME ZONE 'Asia/Shanghai', 'MM-DD HH24:MI') AS issued_at,
                               to_char(s.expires_at AT TIME ZONE 'Asia/Shanghai', 'MM-DD HH24:MI') AS expires_at,
                               s.revoked_at IS NOT NULL AS revoked,
                               (s.revoked_at IS NULL AND s.expires_at > now()) AS online
                        """ + SESSION_FROM + where
                        + " ORDER BY s.issued_at DESC LIMIT ? OFFSET ?",
                SESSION_MAPPER, pageArgs.toArray());
        return new SessionPage(total == null ? 0 : total, items);
    }

    /** 强制下线：只改 revoked_at，不动令牌、不删行，便于事后取证。 */
    public int revokeSession(String sessionId) {
        return jdbc.update(
                "UPDATE uniauth.session SET revoked_at = now() WHERE id = ? AND revoked_at IS NULL",
                sessionId);
    }

    public int revokeAllSessions() {
        return jdbc.update(
                "UPDATE uniauth.session SET revoked_at = now() WHERE revoked_at IS NULL"
                        + " AND expires_at > now()");
    }

    private static final RowMapper<SessionRow> SESSION_MAPPER = (ResultSet rs, int rowNum) ->
            new SessionRow(
                    rs.getString("id"),
                    rs.getString("sub"),
                    rs.getString("display_name"),
                    rs.getString("app_name"),
                    rs.getString("device"),
                    rs.getString("ip"),
                    rs.getString("ua"),
                    rs.getString("issued_at"),
                    rs.getString("expires_at"),
                    rs.getBoolean("revoked"),
                    rs.getBoolean("online"));

    // ---------------------------------------------------------------- 审计

    /** 审计检索：主体 / 资源 / trace_id 一个输入框，事件与结果用下拉收窄。 */
    public AuditPage searchAudit(String keyword, String event, String result,
                                 String from, String to, int page, int size) {
        StringBuilder where = new StringBuilder(" WHERE 1=1");
        List<Object> args = new ArrayList<>();
        if (keyword != null && !keyword.isBlank()) {
            where.append(" AND (subject ILIKE ? OR object ILIKE ? OR trace_id ILIKE ?)");
            String like = "%" + keyword.trim() + "%";
            args.add(like);
            args.add(like);
            args.add(like);
        }
        if (event != null && !event.isBlank()) {
            where.append(" AND event = ?");
            args.add(event.trim());
        }
        if (result != null && !result.isBlank()) {
            where.append(" AND result = ?");
            args.add(result.trim());
        }
        if (from != null && !from.isBlank()) {
            where.append(" AND ts >= CAST(? AS timestamptz)");
            args.add(from.trim());
        }
        if (to != null && !to.isBlank()) {
            where.append(" AND ts < CAST(? AS timestamptz) + interval '1 day'");
            args.add(to.trim());
        }
        Long total = jdbc.queryForObject(
                "SELECT count(*) FROM uniauth.audit_event" + where, Long.class, args.toArray());
        List<Object> pageArgs = new ArrayList<>(args);
        pageArgs.add(size);
        pageArgs.add((long) (page - 1) * size);
        List<AuditRow> items = jdbc.query("""
                        SELECT id,
                               to_char(ts AT TIME ZONE 'Asia/Shanghai', 'MM-DD HH24:MI:SS') AS ts,
                               subject, app, event, object, result, reason, ip::text AS ip,
                               trace_id, hash
                        FROM uniauth.audit_event
                        """ + where + " ORDER BY id DESC LIMIT ? OFFSET ?",
                AUDIT_MAPPER, pageArgs.toArray());
        return new AuditPage(total == null ? 0 : total, items);
    }

    /** 今日写入量：按上海时区切日，与页面展示一致。 */
    public long countAuditToday() {
        Long count = jdbc.queryForObject("""
                SELECT count(*) FROM uniauth.audit_event
                WHERE ts >= date_trunc('day', now() AT TIME ZONE 'Asia/Shanghai')
                            AT TIME ZONE 'Asia/Shanghai'
                """, Long.class);
        return count == null ? 0 : count;
    }

    public long countAuditTotal() {
        Long count = jdbc.queryForObject(
                "SELECT count(*) FROM uniauth.audit_event", Long.class);
        return count == null ? 0 : count;
    }

    /**
     * 哈希链校验：从最新一条往前逐条重算 hash，并核对 `prev_hash` 等于前一条的 `hash`。
     * 只读最近 limit 条（默认 5000），全量校验属离线归档任务，不做在线全表扫描。
     */
    public ChainCheck verifyChain(int limit) {
        List<ChainRow> rows = jdbc.query("""
                        SELECT id, subject, app, event, object, result, reason, policy_hash,
                               prev_hash, hash
                        FROM uniauth.audit_event ORDER BY id DESC LIMIT ?
                        """,
                (ResultSet rs, int rowNum) -> new ChainRow(
                        rs.getLong("id"), rs.getString("subject"), rs.getString("app"),
                        rs.getString("event"), rs.getString("object"), rs.getString("result"),
                        rs.getString("reason"), rs.getString("policy_hash"),
                        rs.getString("prev_hash"), rs.getString("hash")),
                limit);
        for (int i = 0; i < rows.size(); i++) {
            ChainRow row = rows.get(i);
            String recomputed = AuditHasher.hash(row.prevHash(), row.payload());
            if (!recomputed.equals(row.hash())) {
                return new ChainCheck(false, rows.size(), row.id(), 0L, "hash 不匹配");
            }
            if (i + 1 < rows.size() && !row.prevHash().equals(rows.get(i + 1).hash())) {
                return new ChainCheck(false, rows.size(), row.id(), 0L, "prev_hash 断裂");
            }
        }
        long newest = rows.isEmpty() ? 0 : rows.get(0).id();
        long oldest = rows.isEmpty() ? 0 : rows.get(rows.size() - 1).id();
        return new ChainCheck(true, rows.size(), newest, oldest, null);
    }

    private record ChainRow(long id, String subject, String app, String event, String object,
                            String result, String reason, String policyHash, String prevHash,
                            String hash) {

        /** 与写入时 payload 的键、值完全一致；多一个少一个都会算不出同一个 hash。 */
        Map<String, Object> payload() {
            Map<String, Object> payload = new LinkedHashMap<>();
            payload.put("subject", subject);
            payload.put("app", app);
            payload.put("event", event);
            payload.put("object", object);
            payload.put("result", result);
            payload.put("reason", reason);
            payload.put("policy_hash", policyHash);
            return payload;
        }
    }

    private static final RowMapper<AuditRow> AUDIT_MAPPER = (ResultSet rs, int rowNum) ->
            new AuditRow(
                    rs.getLong("id"),
                    rs.getString("ts"),
                    rs.getString("subject"),
                    rs.getString("app"),
                    rs.getString("event"),
                    rs.getString("object"),
                    rs.getString("result"),
                    rs.getString("reason"),
                    rs.getString("ip"),
                    rs.getString("trace_id"),
                    rs.getString("hash"));

    // ---------------------------------------------------------------- 行类型

    public record UserPage(long total, List<UserRow> items) {
    }

    public record UserRow(long id, String sub, String username, String displayName, String email,
                          int status, boolean mfaEnabled, String lastLoginAt, String orgName,
                          String orgPath, List<String> roleNames, List<Long> roleIds) {
    }

    public record OrgRow(long id, Long parentId, String code, String name, String path, int level,
                         int sort, int status, long userCount) {
    }

    public record RoleRow(long id, String code, String name, Long parentId, String scope, int status,
                          List<String> permissions, long userCount) {
    }

    public record PermissionRow(String code, String name, String description) {
    }

    public record SessionPage(long total, List<SessionRow> items) {
    }

    public record SessionRow(String id, String sub, String displayName, String appName,
                             String device, String ip, String ua, String issuedAt,
                             String expiresAt, boolean revoked, boolean online) {
    }

    public record AuditPage(long total, List<AuditRow> items) {
    }

    public record AuditRow(long id, String ts, String subject, String app, String event,
                           String object, String result, String reason, String ip,
                           String traceId, String hash) {
    }

    /** 哈希链校验结果：ok=false 时给出断点行号，页面只显示「断点 #id」不显示内容。 */
    public record ChainCheck(boolean ok, int checked, long newestId, long oldestId,
                             String reason) {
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
