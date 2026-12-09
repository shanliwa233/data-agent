package com.insightql.uniauth.auth;

import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.Locale;
import org.springframework.security.core.GrantedAuthority;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.userdetails.UserDetails;

/**
 * 登录主体：对外用户名即 sub，令牌 sub 声明取这个值，业务系统只认它。
 */
public class DbUserDetails implements UserDetails {

    private final String sub;
    private final String loginName;
    private final String passwordHash;
    private final String displayName;
    private final String orgPath;
    private final List<GrantedAuthority> authorities;
    private final boolean locked;

    public DbUserDetails(String sub, String loginName, String passwordHash, String displayName,
                         String orgPath, Collection<String> roleCodes) {
        this(sub, loginName, passwordHash, displayName, orgPath, roleCodes, false);
    }

    public DbUserDetails(String sub, String loginName, String passwordHash, String displayName,
                         String orgPath, Collection<String> roleCodes, boolean locked) {
        this.sub = sub;
        this.loginName = loginName;
        this.passwordHash = passwordHash;
        this.displayName = displayName;
        this.orgPath = orgPath;
        List<GrantedAuthority> granted = new ArrayList<>();
        granted.add(new SimpleGrantedAuthority("ROLE_USER"));
        for (String code : roleCodes) {
            granted.add(new SimpleGrantedAuthority("ROLE_" + code.toUpperCase(Locale.ROOT)));
        }
        this.authorities = List.copyOf(granted);
        this.locked = locked;
    }

    @Override
    public Collection<? extends GrantedAuthority> getAuthorities() {
        return authorities;
    }

    @Override
    public String getPassword() {
        return passwordHash;
    }

    @Override
    public String getUsername() {
        return sub;
    }

    @Override
    public boolean isAccountNonExpired() {
        return true;
    }

    @Override
    public boolean isAccountNonLocked() {
        return !locked;
    }

    @Override
    public boolean isCredentialsNonExpired() {
        return true;
    }

    @Override
    public boolean isEnabled() {
        return true;
    }

    public String getLoginName() {
        return loginName;
    }

    public String getDisplayName() {
        return displayName;
    }

    public String getOrgPath() {
        return orgPath;
    }
}
