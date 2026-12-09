package com.insightql.uniauth.policy;

import java.util.List;

/**
 * 权限点批量校验结果：`results[]` 与 `checks` 一一对应，`ttl` 告诉调用方缓多久。
 */
public record BatchCheckResult(List<Boolean> results, int ttl, String policyHash) {
}
