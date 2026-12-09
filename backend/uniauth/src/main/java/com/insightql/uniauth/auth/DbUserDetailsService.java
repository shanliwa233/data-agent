package com.insightql.uniauth.auth;

import com.insightql.uniauth.identity.IdentityMapper;
import com.insightql.uniauth.identity.UserRow;
import java.util.Optional;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.security.core.userdetails.UserDetailsService;
import org.springframework.security.core.userdetails.UsernameNotFoundException;
import org.springframework.stereotype.Service;

/**
 * 账号密码登录：用户身份来自 uniauth.user，密码哈希来自 uniauth.credential（bcrypt）。
 */
@Service
public class DbUserDetailsService implements UserDetailsService {

    private final IdentityMapper mapper;
    private final LoginAttemptService attempts;

    public DbUserDetailsService(IdentityMapper mapper, LoginAttemptService attempts) {
        this.mapper = mapper;
        this.attempts = attempts;
    }

    @Override
    public UserDetails loadUserByUsername(String username) throws UsernameNotFoundException {
        UserRow user = mapper.findUserByUsername(username);
        if (user == null) {
            throw new UsernameNotFoundException("账号不存在或已停用");
        }
        String passwordHash = mapper.findPasswordHash(user.getId());
        if (passwordHash == null) {
            throw new UsernameNotFoundException("账号未设置密码，请走统一身份接入");
        }
        String orgPath = Optional.ofNullable(mapper.findPrimaryOrgPath(user.getId())).orElse("/");
        return new DbUserDetails(user.getSub(), user.getUsername(), passwordHash, user.getDisplayName(),
                orgPath, mapper.findRoleCodes(user.getId()), attempts.isLocked(user.getUsername()));
    }
}
