package com.insightql.uniauth.auth;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

/** 登录失败锁定：5 次锁 15 分钟，成功清零，过期自动解锁。 */
class LoginAttemptServiceTest {

    @Test
    void fiveFailuresLockTheAccount() {
        LoginAttemptService service = new LoginAttemptService();
        long now = 1_000_000L;
        for (int i = 0; i < LoginAttemptService.MAX_FAILURES; i++) {
            service.onFailureAt("admin", now);
        }
        assertTrue(service.isLockedAt("admin", now));
        // 未到 15 分钟仍锁
        assertTrue(service.isLockedAt("admin", now + LoginAttemptService.LOCK_DURATION.toMillis() - 1));
        // 到点自动解锁
        assertFalse(service.isLockedAt("admin", now + LoginAttemptService.LOCK_DURATION.toMillis()));
    }

    @Test
    void fourFailuresDoNotLock() {
        LoginAttemptService service = new LoginAttemptService();
        for (int i = 0; i < LoginAttemptService.MAX_FAILURES - 1; i++) {
            service.onFailureAt("analyst01", 0L);
        }
        assertFalse(service.isLockedAt("analyst01", 0L));
        assertEquals(4, service.failureCount("analyst01"));
    }

    @Test
    void successResetsCounter() {
        LoginAttemptService service = new LoginAttemptService();
        service.onFailureAt("admin", 0L);
        service.onFailureAt("admin", 0L);
        service.onSuccess("admin");
        assertEquals(0, service.failureCount("admin"));
        assertFalse(service.isLockedAt("admin", 0L));
    }

    @Test
    void lockSurvivesFurtherFailuresWithoutExtendingWindow() {
        LoginAttemptService service = new LoginAttemptService();
        long now = 5_000L;
        for (int i = 0; i < LoginAttemptService.MAX_FAILURES; i++) {
            service.onFailureAt("admin", now);
        }
        service.onFailureAt("admin", now + 60_000L);
        assertTrue(service.isLockedAt("admin", now + 60_000L));
        assertFalse(service.isLockedAt("admin", now + LoginAttemptService.LOCK_DURATION.toMillis()));
    }
}
