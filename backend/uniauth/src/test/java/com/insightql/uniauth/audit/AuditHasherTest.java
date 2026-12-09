package com.insightql.uniauth.audit;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.LinkedHashMap;
import java.util.Map;
import org.junit.jupiter.api.Test;

/**
 * 哈希链的稳定性：同内容不同键序必须同 hash；prev_hash 变化必须换 hash。
 */
class AuditHasherTest {

    @Test
    void hashIsOrderInsensitiveAndChainSensitive() {
        Map<String, Object> first = new LinkedHashMap<>();
        first.put("event", "login.success");
        first.put("subject", "sub_10001");

        Map<String, Object> second = new LinkedHashMap<>();
        second.put("subject", "sub_10001");
        second.put("event", "login.success");

        String zero = "0".repeat(64);
        assertThat(AuditHasher.hash(zero, first)).isEqualTo(AuditHasher.hash(zero, second));
        assertThat(AuditHasher.hash(zero, first)).isNotEqualTo(AuditHasher.hash("a".repeat(64), first));
        assertThat(AuditHasher.hash(zero, first)).hasSize(64);
    }
}
