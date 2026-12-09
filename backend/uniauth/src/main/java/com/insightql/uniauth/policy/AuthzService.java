package com.insightql.uniauth.policy;

import com.insightql.uniauth.audit.AuditEventWriter;
import com.insightql.uniauth.common.ApiException;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 授权决策服务（P0-10 / P0-11 / P0-12）：
 * 权限点批量校验、数据范围求值、策略变更后的缓存失效与事件推送。
 *
 * 求值只用认证库数据，平台侧不自造规则；查不到人即拒绝，不做「默认放行」。
 */
@Service
public class AuthzService {

    static final String APP_TEXT2SQL = "text2sql";
    private static final int MAX_CHECKS = 50;

    private final AuthzMapper mapper;
    private final PolicyCache cache;
    private final PolicyChangedNotifier notifier;
    private final AuditEventWriter auditWriter;
    private final int ttlSeconds;

    public AuthzService(AuthzMapper mapper,
                        PolicyCache cache,
                        PolicyChangedNotifier notifier,
                        AuditEventWriter auditWriter,
                        @Value("${uniauth.authz.cache-ttl-seconds:60}") int ttlSeconds) {
        this.mapper = mapper;
        this.cache = cache;
        this.notifier = notifier;
        this.auditWriter = auditWriter;
        this.ttlSeconds = Math.min(Math.max(ttlSeconds, 1), 60);
    }

    /** 批量校验权限点：一次取齐角色与权限点，内存做集合运算，返回与 checks 等长的布尔序列。 */
    public BatchCheckResult batchCheck(String sub, String app, List<String> checks) {
        if (checks == null || checks.isEmpty()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "checks 不能为空");
        }
        if (checks.size() > MAX_CHECKS) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "单次最多校验 50 个权限点");
        }
        Set<String> permissions = permissionsOf(sub, app);
        List<Boolean> results = new ArrayList<>(checks.size());
        for (String code : checks) {
            results.add(permissions.contains(code));
        }
        return new BatchCheckResult(results, ttlSeconds, PolicyEvaluator.hashOfPermissions(permissions));
    }

    /** 单点校验：供认证中心自身的管理接口使用（如策略编辑要求 text2sql:admin）。 */
    public boolean hasPermission(String sub, String app, String code) {
        return permissionsOf(sub, app).contains(code);
    }

    /** 数据范围：策略求值结果；没有可见表即 403，不返回空范围让人误用。 */
    public DataScopeResult dataScope(String sub, String app, String datasource) {
        String cacheKey = "authz:" + app + ":" + sub + ":" + datasource;
        Object cached = cache.get(cacheKey).orElse(null);
        if (cached instanceof DataScopeResult cachedScope) {
            return cachedScope;
        }
        AuthzUserRow user = mapper.findUserBySub(sub);
        if (user == null) {
            throw new ApiException(HttpStatus.FORBIDDEN, "AUTHZ_DENIED", "用户不存在或已停用");
        }
        List<String> roleCodes = mapper.findRoleCodes(user.getId());
        List<PolicyRow> policies = mapper.findPolicies(sub, roleCodes);
        DataScopeResult result = PolicyEvaluator.evaluate(datasource, policies);
        if (result.tables().isEmpty()) {
            throw new ApiException(HttpStatus.FORBIDDEN, "AUTHZ_DENIED", "当前账号没有该数据源的数据权限");
        }
        cache.put(cacheKey, result);
        return result;
    }

    /**
     * 策略变更：改条件/脱敏/状态 → 本进程按应用失效 → 推 `policy.changed` → 写审计。
     * 三步顺序固定：先落库再失效，避免推送成功但库里没改。
     */
    @Transactional
    public PolicyRow updatePolicy(long policyId, String condition, String maskColumns,
                                  Integer status, String operator) {
        PolicyRow before = mapper.findPolicyById(policyId);
        if (before == null) {
            throw new ApiException(HttpStatus.NOT_FOUND, "INVALID_ARGUMENT", "策略不存在");
        }
        int updated = mapper.updatePolicy(policyId, condition, maskColumns, status);
        if (updated == 0) {
            throw new ApiException(HttpStatus.CONFLICT, "INVALID_ARGUMENT", "策略更新失败，请重试");
        }
        PolicyRow after = mapper.findPolicyById(policyId);
        cache.invalidateApp(APP_TEXT2SQL);
        String hash = PolicyEvaluator.hashOf(APP_TEXT2SQL, List.of(after));
        notifier.notifyPolicyChanged(APP_TEXT2SQL, hash);
        auditWriter.write(operator, APP_TEXT2SQL, "policy.update", "policy:" + policyId,
                "success", summarize(before, after), hash);
        return after;
    }

    private Set<String> permissionsOf(String sub, String app) {
        String cacheKey = "authz:" + app + ":" + sub + ":perms";
        Object cached = cache.get(cacheKey).orElse(null);
        if (cached instanceof Set<?> cachedSet) {
            @SuppressWarnings("unchecked")
            Set<String> typed = (Set<String>) cachedSet;
            return typed;
        }
        AuthzUserRow user = mapper.findUserBySub(sub);
        Set<String> permissions = new TreeSet<>();
        if (user != null) {
            permissions.addAll(mapper.findPermissionCodes(user.getId(), app));
        }
        cache.put(cacheKey, permissions);
        return permissions;
    }

    private static String summarize(PolicyRow before, PolicyRow after) {
        return "condition:" + before.getCondition() + "->" + after.getCondition();
    }
}
