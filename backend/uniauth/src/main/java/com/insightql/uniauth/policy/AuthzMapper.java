package com.insightql.uniauth.policy;

import java.util.List;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

/**
 * 授权求值只读查询：用户 → 角色（含继承链）→ 权限点 → 策略。
 * 每次请求把四段一次取齐再做内存集合运算，禁止按角色逐条查（N+1）。
 */
@Mapper
public interface AuthzMapper {

    @Select("""
            SELECT id, sub, status
            FROM uniauth."user"
            WHERE sub = #{sub} AND status = 1
            """)
    AuthzUserRow findUserBySub(@Param("sub") String sub);

    @Select("""
            WITH RECURSIVE role_tree AS (
                SELECT role.id, role.code, role.parent_id
                FROM uniauth.role role
                JOIN uniauth.user_role user_role ON user_role.role_id = role.id
                WHERE user_role.user_id = #{userId} AND role.status = 1
                UNION
                SELECT parent.id, parent.code, parent.parent_id
                FROM uniauth.role parent
                JOIN role_tree child ON child.parent_id = parent.id
                WHERE parent.status = 1
            )
            SELECT DISTINCT code FROM role_tree
            """)
    List<String> findRoleCodes(@Param("userId") long userId);

    @Select("""
            WITH RECURSIVE role_tree AS (
                SELECT role.id, role.parent_id
                FROM uniauth.role role
                JOIN uniauth.user_role user_role ON user_role.role_id = role.id
                WHERE user_role.user_id = #{userId} AND role.status = 1
                UNION
                SELECT parent.id, parent.parent_id
                FROM uniauth.role parent
                JOIN role_tree child ON child.parent_id = parent.id
                WHERE parent.status = 1
            )
            SELECT DISTINCT permission.code
            FROM role_tree tree
            JOIN uniauth.role_permission role_permission ON role_permission.role_id = tree.id
            JOIN uniauth.app_permission permission ON permission.id = role_permission.permission_id
            JOIN uniauth.app app ON app.id = permission.app_id
            WHERE app.code = #{app}
            """)
    List<String> findPermissionCodes(@Param("userId") long userId, @Param("app") String app);

    @Select("""
            <script>
            SELECT id, name, subject_type, subject_id, resource, effect, condition,
                   mask_columns::text AS mask_columns, priority, status,
                   to_char(updated_at, 'YYYY-MM-DD"T"HH24:MI:SS.US') AS updated_at
            FROM uniauth.policy
            WHERE status = 1 AND (
                (subject_type = 'user' AND subject_id = #{sub})
                <if test="roleCodes != null and roleCodes.size() > 0">
                OR (subject_type = 'role' AND subject_id IN
                    <foreach item="code" collection="roleCodes" open="(" separator="," close=")">
                        #{code}
                    </foreach>)
                </if>
            )
            ORDER BY priority DESC, id
            </script>
            """)
    List<PolicyRow> findPolicies(@Param("sub") String sub, @Param("roleCodes") List<String> roleCodes);

    @Update("""
            UPDATE uniauth.policy
            SET condition = COALESCE(#{condition}, condition),
                mask_columns = COALESCE(CAST(#{maskColumns} AS jsonb), mask_columns),
                status = COALESCE(#{status}, status),
                updated_at = now()
            WHERE id = #{id}
            """)
    int updatePolicy(@Param("id") long id,
                     @Param("condition") String condition,
                     @Param("maskColumns") String maskColumns,
                     @Param("status") Integer status);

    @Select("""
            SELECT id, name, subject_type, subject_id, resource, effect, condition,
                   mask_columns::text AS mask_columns, priority, status,
                   to_char(updated_at, 'YYYY-MM-DD"T"HH24:MI:SS.US') AS updated_at
            FROM uniauth.policy
            WHERE id = #{id}
            """)
    PolicyRow findPolicyById(@Param("id") long id);
}
