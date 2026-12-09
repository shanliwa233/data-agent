package com.insightql.uniauth.api;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.insightql.uniauth.common.ApiException;
import com.insightql.uniauth.policy.AuthzService;
import com.insightql.uniauth.policy.BatchCheckResult;
import com.insightql.uniauth.policy.DataScopeResult;
import com.insightql.uniauth.policy.PolicyRow;
import java.util.List;
import java.util.Map;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 授权对外接口（docs/03 §4.1）：权限点批量校验、数据范围、策略变更。
 * 调用方带用户访问令牌；`sub` 只允许等于令牌主体，防止替他人鉴权。
 */
@RestController
@RequestMapping("/api/v1")
public class AuthzController {

    private static final String APP_TEXT2SQL = "text2sql";
    private static final String PERMISSION_ADMIN = "text2sql:admin";

    private final AuthzService authzService;
    private final ObjectMapper objectMapper;

    public AuthzController(AuthzService authzService, ObjectMapper objectMapper) {
        this.authzService = authzService;
        this.objectMapper = objectMapper;
    }

    /** 权限点批量校验：`results[]` 与 `checks` 一一对应，`ttl` 供调用方缓存。 */
    @PostMapping("/authz/batch-check")
    public BatchCheckResult batchCheck(@RequestBody BatchCheckRequest request, Authentication authentication) {
        if (request == null || request.checks() == null) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "checks 不能为空");
        }
        String app = request.app() == null || request.app().isBlank() ? APP_TEXT2SQL : request.app();
        String actor = authentication.getName();
        if (request.sub() != null && !request.sub().equals(actor)) {
            throw new ApiException(HttpStatus.FORBIDDEN, "AUTHZ_DENIED", "只能校验令牌主体的权限点");
        }
        return authzService.batchCheck(actor, app, request.checks());
    }

    /** 数据范围：平台每次执行前取，缺 policy_hash 就拒绝执行。 */
    @GetMapping("/data-scope")
    public DataScopeResponse dataScope(@RequestParam(defaultValue = APP_TEXT2SQL) String app,
                                       @RequestParam String datasource,
                                       Authentication authentication) {
        DataScopeResult scope = authzService.dataScope(authentication.getName(), app, datasource);
        return new DataScopeResponse(
                datasource,
                scope.tables(),
                scope.denyTables(),
                scope.rowFilter(),
                scope.denyColumns(),
                scope.maskColumns(),
                60,
                scope.policyHash());
    }

    /** 策略变更（控制台「数据权限策略」页调用）：要求 text2sql:admin，变更后立即推事件。 */
    @PatchMapping("/policies/{id}")
    public PolicyView updatePolicy(@PathVariable long id,
                                   @RequestBody PolicyUpdateRequest request,
                                   Authentication authentication) {
        String actor = authentication.getName();
        if (!authzService.hasPermission(actor, APP_TEXT2SQL, PERMISSION_ADMIN)) {
            throw new ApiException(HttpStatus.FORBIDDEN, "AUTHZ_DENIED", "缺少权限点 " + PERMISSION_ADMIN);
        }
        String maskJson = null;
        if (request.maskColumns() != null) {
            try {
                maskJson = objectMapper.writeValueAsString(request.maskColumns());
            } catch (JsonProcessingException exception) {
                throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "脱敏配置格式不正确");
            }
        }
        PolicyRow row = authzService.updatePolicy(
                id, request.condition(), maskJson, request.status(), actor);
        return new PolicyView(row.getId(), row.getCondition(), row.getStatus(), row.getUpdatedAt());
    }

    public record BatchCheckRequest(String sub, String app, List<String> checks) {
    }

    public record DataScopeResponse(
            String datasource,
            List<String> tables,
            List<String> denyTables,
            String rowFilter,
            List<String> denyColumns,
            Map<String, String> maskColumns,
            int expiresIn,
            String policyHash) {
    }

    public record PolicyUpdateRequest(String condition, Map<String, String> maskColumns, Integer status) {
    }

    private record PolicyView(Long id, String condition, Integer status, String updatedAt) {
    }
}
