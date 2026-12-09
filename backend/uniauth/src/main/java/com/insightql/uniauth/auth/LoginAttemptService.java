package com.insightql.uniauth.auth;

import java.time.Duration;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import org.springframework.stereotype.Service;

/**
 * 登录失败锁定：同一登录名连续失败 5 次锁 15 分钟，成功后清零。
 *
 * <p>进程内计数，重启即清空；多实例部署时应换成 Redis（P2 再做）。锁定只影响密码登录，
 * 已签发令牌与 OIDC 流程不受影响。
 */
@Service
public class LoginAttemptService {

    static final int MAX_FAILURES = 5;
    static final Duration LOCK_DURATION = Duration.ofMinutes(15);

    private static final class Attempt {
        int failures;
        long lockedUntilMillis;
    }

    private final Map<String, Attempt> attempts = new ConcurrentHashMap<>();
    private final long lockMillis;

    public LoginAttemptService() {
        this(LOCK_DURATION.toMillis());
    }

    LoginAttemptService(long lockMillis) {
        this.lockMillis = lockMillis;
    }

    public boolean isLocked(String loginName) {
        return isLockedAt(loginName, System.currentTimeMillis());
    }

    boolean isLockedAt(String loginName, long nowMillis) {
        Attempt attempt = attempts.get(loginName);
        if (attempt == null || attempt.lockedUntilMillis == 0) {
            return false;
        }
        if (attempt.lockedUntilMillis <= nowMillis) {
            attempts.remove(loginName);
            return false;
        }
        return true;
    }

    public void onFailure(String loginName) {
        onFailureAt(loginName, System.currentTimeMillis());
    }

    void onFailureAt(String loginName, long nowMillis) {
        Attempt attempt = attempts.computeIfAbsent(loginName, key -> new Attempt());
        synchronized (attempt) {
            if (attempt.lockedUntilMillis > nowMillis) {
                return;
            }
            attempt.failures += 1;
            if (attempt.failures >= MAX_FAILURES) {
                attempt.lockedUntilMillis = nowMillis + lockMillis;
                attempt.failures = 0;
            }
        }
    }

    public void onSuccess(String loginName) {
        attempts.remove(loginName);
    }

    /** 测试与运维排查用：当前失败次数（不含已锁定）。 */
    int failureCount(String loginName) {
        Attempt attempt = attempts.get(loginName);
        return attempt == null ? 0 : attempt.failures;
    }
}
