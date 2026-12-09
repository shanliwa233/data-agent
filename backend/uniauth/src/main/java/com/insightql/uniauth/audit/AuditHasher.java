package com.insightql.uniauth.audit;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.Map;
import java.util.TreeMap;

/**
 * 审计哈希链：hash = sha256(prev_hash || 规范化 JSON(payload))；
 * 规范化 = 键按字典序、无多余空白，保证跨进程可复现。
 */
public final class AuditHasher {

    private static final ObjectMapper MAPPER = new ObjectMapper();

    private AuditHasher() {
    }

    public static String hash(String prevHash, Map<String, Object> payload) {
        TreeMap<String, Object> canonical = new TreeMap<>(payload);
        try {
            String json = MAPPER.writeValueAsString(canonical);
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] hash = digest.digest((prevHash + json).getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(hash);
        } catch (JsonProcessingException | NoSuchAlgorithmException exception) {
            throw new IllegalStateException("审计哈希计算失败", exception);
        }
    }
}
