package com.insightql.uniauth.policy;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.List;
import org.junit.jupiter.api.Test;

/**
 * 策略求值矩阵：并集、继承后的多角色合并、空策略、DENY 优先、脱敏覆盖、指纹可复现。
 * 纯单元测试，不启动 Spring，不需要数据库。
 */
class PolicyEvaluatorTest {

    private static final String DS = "live_dw";

    private static PolicyRow policy(long id, String subjectId, String resource, String effect,
                                    String condition, String mask, int priority) {
        PolicyRow row = new PolicyRow();
        row.setId(id);
        row.setName("测试策略" + id);
        row.setSubjectType("role");
        row.setSubjectId(subjectId);
        row.setResource(resource);
        row.setEffect(effect);
        row.setCondition(condition);
        row.setMaskColumns(mask);
        row.setPriority(priority);
        row.setStatus(1);
        row.setUpdatedAt("2026-12-09T10:00:00.000000");
        return row;
    }

    @Test
    void wildcardAllowWithConditionYieldsAllTablesAndRowFilter() {
        DataScopeResult scope = PolicyEvaluator.evaluate(DS, List.of(
                policy(1, "analyst", "live_dw.*", "allow", "region IN ('华东')",
                        "{\"nickname\":\"name\"}", 100)));

        assertThat(scope.tables()).containsExactly("*");
        assertThat(scope.rowFilter()).isEqualTo("(region IN ('华东'))");
        assertThat(scope.maskColumns()).containsEntry("nickname", "name");
        assertThat(scope.policyHash()).hasSize(8);
    }

    @Test
    void multipleAllowPoliciesAreUnionedAndConditionsAreAnded() {
        DataScopeResult scope = PolicyEvaluator.evaluate(DS, List.of(
                policy(1, "analyst", "live_dw.dws_live_session_stat", "allow", "dt >= '2026-11-01'", null, 100),
                policy(2, "analyst", "live_dw.ads_gmv_overview_day", "allow", null, null, 90)));

        assertThat(scope.tables()).containsExactly("ads_gmv_overview_day", "dws_live_session_stat");
        assertThat(scope.rowFilter()).isEqualTo("(dt >= '2026-11-01')");
    }

    @Test
    void emptyPolicyListDeniesEverything() {
        DataScopeResult scope = PolicyEvaluator.evaluate(DS, List.of());
        assertThat(scope.tables()).isEmpty();
        assertThat(scope.rowFilter()).isNull();
    }

    @Test
    void denyColumnAndDenyTableWinOverAllow() {
        DataScopeResult scope = PolicyEvaluator.evaluate(DS, List.of(
                policy(1, "analyst", "live_dw.*", "allow", null, null, 100),
                policy(2, "analyst", "live_dw.dim_user.city_level", "deny", null, null, 200),
                policy(3, "analyst", "live_dw.dim_user.region", "deny", null, null, 200)));

        assertThat(scope.denyColumns()).containsExactly("city_level", "region");

        DataScopeResult tableDenied = PolicyEvaluator.evaluate(DS, List.of(
                policy(1, "analyst", "live_dw.*", "allow", null, null, 100),
                policy(2, "analyst", "live_dw.dwd_order", "deny", null, null, 200)));
        assertThat(tableDenied.tables()).containsExactly("*");
        assertThat(tableDenied.denyTables()).containsExactly("dwd_order");
    }

    @Test
    void denyAllYieldsEmptyTables() {
        DataScopeResult scope = PolicyEvaluator.evaluate(DS, List.of(
                policy(1, "analyst", "live_dw.*", "allow", null, null, 100),
                policy(2, "analyst", "live_dw.*", "deny", null, null, 999)));
        assertThat(scope.tables()).isEmpty();
    }

    @Test
    void highPriorityMaskOverridesLowPriority() {
        DataScopeResult scope = PolicyEvaluator.evaluate(DS, List.of(
                policy(1, "analyst", "live_dw.*", "allow", null, "{\"nickname\":\"name\",\"phone\":\"phone\"}", 10),
                policy(2, "analyst", "live_dw.dim_user", "allow", null, "{\"nickname\":\"hash\"}", 300)));

        assertThat(scope.maskColumns()).containsEntry("nickname", "hash");
        assertThat(scope.maskColumns()).containsEntry("phone", "phone");
    }

    @Test
    void otherDatasourcePoliciesAreIgnored() {
        DataScopeResult scope = PolicyEvaluator.evaluate(DS, List.of(
                policy(1, "analyst", "doris_sales.*", "allow", "region IN ('华南')", null, 100)));
        assertThat(scope.tables()).isEmpty();
    }

    @Test
    void policyHashIsReproducibleAndChangesWithCondition() {
        List<PolicyRow> policies = List.of(
                policy(1, "analyst", "live_dw.*", "allow", "region IN ('华东')", null, 100));
        String first = PolicyEvaluator.hashOf(DS, policies);
        String second = PolicyEvaluator.hashOf(DS, List.of(
                policy(1, "analyst", "live_dw.*", "allow", "region IN ('华东')", null, 100)));
        assertThat(first).isEqualTo(second).hasSize(8);

        PolicyRow changed = policy(1, "analyst", "live_dw.*", "allow", "region IN ('华南')", null, 100);
        assertThat(PolicyEvaluator.hashOf(DS, List.of(changed))).isNotEqualTo(first);
    }

    @Test
    void permissionHashIsOrderInsensitive() {
        String first = PolicyEvaluator.hashOfPermissions(List.of("text2sql:chat:ask", "text2sql:sql:view"));
        String second = PolicyEvaluator.hashOfPermissions(List.of("text2sql:sql:view", "text2sql:chat:ask"));
        assertThat(first).isEqualTo(second).hasSize(8);
    }
}
