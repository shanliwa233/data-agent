package com.insightql.uniauth.policy;

import java.util.List;
import java.util.Map;

/**
 * data-scope 求值结果：`tables` / `deny_tables` / `row_filter` / `deny_columns` / `mask_columns` / `policy_hash`。
 *
 * `tables` 里的 `*` 表示该数据源全部表可见（策略写成 `live_dw.*` 时的展开约定）；
 * 此时若存在表级 DENY，用 `deny_tables` 表达「除这些表以外」，平台做减法后再进召回白名单。
 */
public record DataScopeResult(
        List<String> tables,
        List<String> denyTables,
        String rowFilter,
        List<String> denyColumns,
        Map<String, String> maskColumns,
        String policyHash) {
}
