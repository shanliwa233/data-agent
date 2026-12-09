package com.insightql.uniauth.api;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.PropertyNamingStrategies;
import com.insightql.uniauth.policy.BatchCheckResult;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import org.junit.jupiter.api.Test;

/**
 * P0-17 契约测试：认证中心 DTO 与 {@code contracts/} 里的 JSON Schema 必须同形。
 * 不引入 JSON Schema 库（Maven 侧只多一层结构比对），字段增减、改名、必填缺失都会在这里红。
 */
class ContractSchemaTest {

    /** 与 application.yml 的 snake_case 输出保持一致；用官方序列化而不是手拼 JSON。 */
    private static final ObjectMapper MAPPER = new ObjectMapper()
            .setPropertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE);

    private static Path contractsRoot() {
        Path fromModule = Path.of("..", "..", "contracts");
        if (Files.isDirectory(fromModule)) {
            return fromModule;
        }
        return Path.of("contracts");
    }

    private static JsonNode schemaOf(String relative) throws IOException {
        return MAPPER.readTree(Files.readString(contractsRoot().resolve(relative)));
    }

    private static Set<String> propertyNames(JsonNode node) {
        Set<String> names = new TreeSet<>();
        node.get("properties").fieldNames().forEachRemaining(names::add);
        return names;
    }

    private static Set<String> fieldNames(JsonNode payload) {
        Set<String> names = new TreeSet<>();
        payload.fieldNames().forEachRemaining(names::add);
        return names;
    }

    private static List<String> requiredOf(JsonNode schema) {
        List<String> required = new ArrayList<>();
        schema.get("required").forEach(node -> required.add(node.asText()));
        return required;
    }

    @Test
    void dataScopeResponseMatchesContract() throws IOException {
        AuthzController.DataScopeResponse response = new AuthzController.DataScopeResponse(
                "live_dw",
                List.of("*"),
                List.of("dwd_order_detail"),
                "(region IN ('华东'))",
                List.of("city_level"),
                Map.of("phone", "phone"),
                60,
                "050931fd");

        JsonNode actual = MAPPER.valueToTree(response);
        JsonNode contract = schemaOf("authz/data-scope.response.schema.json");

        assertThat(fieldNames(actual)).isEqualTo(propertyNames(contract));
        assertThat(fieldNames(actual)).containsAll(requiredOf(contract));
        assertThat(actual.get("policy_hash").asText()).matches("^[0-9a-f]{8}$");
        assertThat(actual.get("expires_in").asInt()).isBetween(1, 60);
        assertThat(actual.get("tables").isArray()).isTrue();
        assertThat(actual.get("mask_columns").get("phone").asText()).isEqualTo("phone");
    }

    @Test
    void batchCheckResponseMatchesContract() throws IOException {
        BatchCheckResult result = new BatchCheckResult(List.of(true, false), 60, "8f3ac1e2");

        JsonNode actual = MAPPER.valueToTree(result);
        JsonNode contract = schemaOf("authz/batch-check.response.schema.json");

        assertThat(fieldNames(actual)).isEqualTo(propertyNames(contract));
        assertThat(fieldNames(actual)).containsAll(requiredOf(contract));
        assertThat(actual.get("results").isArray()).isTrue();
        assertThat(actual.get("results").get(0).isBoolean()).isTrue();
        assertThat(actual.get("ttl").asInt()).isBetween(1, 60);
    }

    @Test
    void webhookEventNamesAreTheContractEnum() throws IOException {
        JsonNode contract = schemaOf("events/webhook.request.schema.json");
        Set<String> allowed = new TreeSet<>();
        contract.get("properties").get("event").get("enum").forEach(node -> allowed.add(node.asText()));

        // 与 docs/03 §4.1 列的四类事件一一对应；新增事件必须先改 schema。
        assertThat(allowed).containsExactly(
                "policy.changed", "role.changed", "user.created", "user.disabled");
    }
}