package com.insightql.uniauth.policy;

import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

/**
 * 授权结果缓存：TTL 硬上限 60s，`policy.changed` 按应用全量失效（红线 12）。
 *
 * 键形如 `authz:{app}:{sub}:{scope}`，与 docs/02 §3.2 的 `perm:{sub}:{app}` 语义一致；
 * 值里带 policy_hash，便于日志核对「哪套策略算出的结果」。
 */
@Component
public class PolicyCache {

    private static final int MAX_TTL_SECONDS = 60;

    private final long ttlMillis;
    private final Map<String, Entry> store = new ConcurrentHashMap<>();

    public PolicyCache(@Value("${uniauth.authz.cache-ttl-seconds:60}") int ttlSeconds) {
        // 配置写错也不放宽：超过 60s 一律按 60s 处理。
        this.ttlMillis = Math.min(Math.max(ttlSeconds, 1), MAX_TTL_SECONDS) * 1000L;
    }

    public Optional<Object> get(String key) {
        Entry entry = store.get(key);
        if (entry == null) {
            return Optional.empty();
        }
        if (entry.expiresAt() <= System.currentTimeMillis()) {
            store.remove(key, entry);
            return Optional.empty();
        }
        return Optional.of(entry.value());
    }

    public void put(String key, Object value) {
        store.put(key, new Entry(value, System.currentTimeMillis() + ttlMillis));
    }

    /** 策略或角色变更后按应用全量失效：不做增量猜测，宁可多算一次。 */
    public int invalidateApp(String app) {
        String prefix = "authz:" + app + ":";
        int before = store.size();
        store.keySet().removeIf(key -> key.startsWith(prefix));
        return before - store.size();
    }

    public int size() {
        return store.size();
    }

    public int ttlSeconds() {
        return (int) (ttlMillis / 1000);
    }

    private record Entry(Object value, long expiresAt) {
    }
}
