package com.insightql.uniauth.identity;

import java.util.List;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Result;
import org.apache.ibatis.annotations.Results;
import org.apache.ibatis.annotations.Select;

/**
 * 认证中心只读身份查询：应用注册、用户、密码哈希、主组织与角色编码。
 * 禁止在这里写业务数据，认证库不存业务表。
 */
@Mapper
public interface IdentityMapper {

    @Select("""
            SELECT id, code, name, client_id, client_secret_hash, redirect_uris, scopes, token_ttl, status
            FROM uniauth.app
            WHERE client_id = #{clientId} AND status = 1
            """)
    @Results({
            @Result(column = "client_id", property = "clientId"),
            @Result(column = "client_secret_hash", property = "clientSecretHash"),
            @Result(column = "redirect_uris", property = "redirectUris", typeHandler = StringArrayTypeHandler.class),
            @Result(column = "scopes", property = "scopes", typeHandler = StringArrayTypeHandler.class),
            @Result(column = "token_ttl", property = "tokenTtl")
    })
    AppRow findAppByClientId(@Param("clientId") String clientId);

    @Select("""
            SELECT id, sub, username, display_name, status, mfa_enabled
            FROM uniauth."user"
            WHERE username = #{username} AND status = 1
            """)
    UserRow findUserByUsername(@Param("username") String username);

    @Select("""
            SELECT password_hash
            FROM uniauth.credential
            WHERE user_id = #{userId}
            """)
    String findPasswordHash(@Param("userId") long userId);

    @Select("""
            SELECT org.path
            FROM uniauth.user_org user_org
            JOIN uniauth.org org ON org.id = user_org.org_id
            WHERE user_org.user_id = #{userId} AND user_org.is_primary = true
            """)
    String findPrimaryOrgPath(@Param("userId") long userId);

    @Select("""
            SELECT role.code
            FROM uniauth.user_role user_role
            JOIN uniauth.role role ON role.id = user_role.role_id
            WHERE user_role.user_id = #{userId} AND role.status = 1
            """)
    List<String> findRoleCodes(@Param("userId") long userId);

    /** 登录成功回写最近登录时间：管理台「最近登录」列直接读这一列。 */
    @org.apache.ibatis.annotations.Update("""
            UPDATE uniauth."user"
            SET last_login_at = now()
            WHERE sub = #{sub}
            """)
    int touchLastLogin(@Param("sub") String sub);
}
