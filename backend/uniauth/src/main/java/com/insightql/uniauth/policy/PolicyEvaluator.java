package com.insightql.uniauth.policy;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Comparator;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;

/**
 * 策略求值：DENY 优先于 ALLOW，多条 ALLOW 取并集，priority 数值大者先合并。
 * 纯函数，不依赖 Spring 与数据库，便于单测；平台拿到结果后不再做任何本地改写。
 */
public final class PolicyEvaluator {

    private static final String WILDCARD = "*";
    private static final String EFFECT_DENY = "deny";
    private static final ObjectMapper MAPPER = new ObjectMapper();

    private PolicyEvaluator() {
    }

    /**
     * 按数据源求值：返回可见表、行级条件、禁见列与脱敏列。
     * 没有任何 ALLOW 命中时返回空 `tables`，由调用方按「拒绝」处理，绝不默认放开。
     */
    public static DataScopeResult evaluate(String datasource, List<PolicyRow> policies) {
        boolean allowAll = false;
        boolean denyAll = false;
        Set<String> allowTables = new TreeSet<>();
        Set<String> deniedTables = new HashSet<>();
        Set<String> denyColumns = new TreeSet<>();
        List<String> conditions = new ArrayList<>();
        Map<String, String> masks = new LinkedHashMap<>();

        List<PolicyRow> ordered = new ArrayList<>(policies);
        ordered.sort(Comparator.comparingInt((PolicyRow row) -> nullSafePriority(row.getPriority()))
                .reversed()
                .thenComparingLong(row -> row.getId() == null ? 0L : row.getId()));

        for (PolicyRow policy : ordered) {
            ResourceRef ref = parseResource(datasource, policy.getResource());
            if (ref == null) {
                continue;
            }
            if (EFFECT_DENY.equalsIgnoreCase(policy.getEffect())) {
                if (ref.column() != null) {
                    denyColumns.add(ref.column());
                } else if (WILDCARD.equals(ref.table())) {
                    denyAll = true;
                } else {
                    deniedTables.add(ref.table());
                }
                continue;
            }
            if (WILDCARD.equals(ref.table())) {
                allowAll = true;
            } else {
                allowTables.add(ref.table());
            }
            String condition = policy.getCondition();
            if (condition != null && !condition.isBlank()) {
                conditions.add("(" + condition.trim() + ")");
            }
        }

        // 脱敏列按优先级从低到高覆盖写入，保证高优先级策略最终生效。
        for (PolicyRow policy : ordered.reversed()) {
            if (EFFECT_DENY.equalsIgnoreCase(policy.getEffect())) {
                continue;
            }
            if (parseResource(datasource, policy.getResource()) == null) {
                continue;
            }
            masks.putAll(parseMask(policy.getMaskColumns()));
        }

        List<String> tables;
        List<String> denyTables = List.of();
        if (denyAll || (!allowAll && allowTables.isEmpty())) {
            tables = List.of();
        } else if (allowAll) {
            // 通配可见时，表级 DENY 只能表达成「除这些表以外」，交给平台做减法。
            tables = List.of(WILDCARD);
            denyTables = List.copyOf(new TreeSet<>(deniedTables));
        } else {
            allowTables.removeAll(deniedTables);
            tables = List.copyOf(allowTables);
        }

        String rowFilter = tables.isEmpty() || conditions.isEmpty() ? null : String.join(" AND ", conditions);
        return new DataScopeResult(
                tables,
                denyTables,
                rowFilter,
                List.copyOf(denyColumns),
                Map.copyOf(masks),
                hashOf(datasource, policies));
    }

    /**
     * 策略快照指纹：把命中的策略按 id 排序，规范化为键有序、无空白的 JSON，取 sha256 前 8 位。
     * 同一份策略在任何进程、任何语言里算出的值必须一致，审计与响应共用它。
     */
    public static String hashOf(String datasource, List<PolicyRow> policies) {
        List<PolicyRow> sorted = new ArrayList<>(policies);
        sorted.sort(Comparator.comparingLong(row -> row.getId() == null ? 0L : row.getId()));
        Map<String, Object> snapshot = new TreeMap<>();
        snapshot.put("datasource", datasource);
        List<Map<String, Object>> items = new ArrayList<>();
        for (PolicyRow policy : sorted) {
            Map<String, Object> item = new TreeMap<>();
            item.put("condition", policy.getCondition());
            item.put("effect", policy.getEffect());
            item.put("id", policy.getId());
            item.put("mask_columns", canonicalMask(policy.getMaskColumns()));
            item.put("priority", nullSafePriority(policy.getPriority()));
            item.put("resource", policy.getResource());
            item.put("updated_at", policy.getUpdatedAt());
            items.add(item);
        }
        snapshot.put("policies", items);
        try {
            return sha256Prefix(MAPPER.writeValueAsString(snapshot));
        } catch (JsonProcessingException exception) {
            throw new IllegalStateException("策略快照序列化失败", exception);
        }
    }

    /** RBAC 快照指纹：同一用户的权限点集合排序后取哈希，用于 batch-check 响应的 policy_hash。 */
    public static String hashOfPermissions(Collection<String> permissionCodes) {
        List<String> sorted = new ArrayList<>(new TreeSet<>(permissionCodes));
        try {
            return sha256Prefix(MAPPER.writeValueAsString(sorted));
        } catch (JsonProcessingException exception) {
            throw new IllegalStateException("权限集合序列化失败", exception);
        }
    }

    private static int nullSafePriority(Integer priority) {
        return priority == null ? 0 : priority;
    }

    private static String canonicalMask(String rawMask) {
        Map<String, String> parsed = parseMask(rawMask);
        if (parsed.isEmpty()) {
            return null;
        }
        try {
            return MAPPER.writeValueAsString(new TreeMap<>(parsed));
        } catch (JsonProcessingException exception) {
            return rawMask;
        }
    }

    @SuppressWarnings("unchecked")
    private static Map<String, String> parseMask(String rawMask) {
        if (rawMask == null || rawMask.isBlank()) {
            return Map.of();
        }
        try {
            Map<String, Object> parsed = MAPPER.readValue(rawMask, Map.class);
            Map<String, String> result = new TreeMap<>();
            parsed.forEach((key, value) -> result.put(String.valueOf(key), String.valueOf(value)));
            return result;
        } catch (JsonProcessingException exception) {
            return Map.of();
        }
    }

    private static ResourceRef parseResource(String datasource, String resource) {
        if (resource == null || datasource == null) {
            return null;
        }
        String prefix = datasource + ".";
        if (!resource.startsWith(prefix)) {
            return null;
        }
        String rest = resource.substring(prefix.length());
        if (rest.isEmpty()) {
            return new ResourceRef(WILDCARD, null);
        }
        String[] parts = rest.split("\\.");
        return switch (parts.length) {
            case 1 -> new ResourceRef(parts[0], null);
            case 2 -> new ResourceRef(parts[0], parts[1]);
            default -> null;
        };
    }

    private static String sha256Prefix(String text) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] hash = digest.digest(text.getBytes(StandardCharsets.UTF_8));
            StringBuilder hex = new StringBuilder(hash.length * 2);
            for (byte value : hash) {
                hex.append(String.format("%02x", value));
            }
            return hex.substring(0, 8);
        } catch (NoSuchAlgorithmException exception) {
            throw new IllegalStateException("JVM 缺少 SHA-256", exception);
        }
    }

    private record ResourceRef(String table, String column) {
    }
}
