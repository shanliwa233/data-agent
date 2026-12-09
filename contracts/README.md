# 跨服务契约（P0-17）

这里是**唯一真相**：认证中心（Java）与问数平台（Python）都按同一份 JSON Schema 校验自己的实现，任何一侧改字段都要先改这里，再改代码。`docs/03-系统架构设计.md` §4.1–4.2 是文字口径，本目录是机器可校验口径。

| 文件 | 方向 | 谁实现 | 谁消费 |
| --- | --- | --- | --- |
| `authz/batch-check.response.schema.json` | 认证中心 → 平台 | `AuthzController.batchCheck` / `BatchCheckResult` | 平台 `AuthzClient.batch_check`、前端 `/api/v1/me/permissions` |
| `authz/data-scope.response.schema.json` | 认证中心 → 平台 | `AuthzController.dataScope` / `DataScopeResponse` | 平台 `AuthzClient.data_scope`、数据源页「数据范围」 |
| `events/webhook.request.schema.json` | 认证中心 → 平台 | 认证中心事件推送 | 平台 `POST /webhooks` |

## 校验方式

- **Python**：`backend/insightql/tests/test_contracts.py` 用 `jsonschema` 校验平台响应模型与解析器，并检查平台 OpenAPI 是否把契约字段声明出去。
- **Java**：`backend/uniauth/src/test/java/com/insightql/uniauth/api/ContractSchemaTest.java` 把真实 DTO 序列化成 snake_case JSON，逐字段与本目录的 schema 对比（属性集、必填项、`policy_hash` 形态）。

两侧都不新增运行时依赖：Java 侧只用 Jackson 读 schema 做结构比对，不引入 JSON Schema 库；Python 侧 `jsonschema` 只在 dev 依赖里。

## 改契约的顺序

1. 改本目录的 schema（字段名、必填、范围）。
2. 改 Java DTO 与 `docs/03` §4。
3. 改平台 pydantic 模型 / 解析器。
4. `uv run pytest tests/test_contracts.py` + `./mvnw test`，两侧必须同时绿。

字段只加不改不改名；确需改名走两期（先加新字段、双写、再删旧字段），不允许一次改两边然后「联调时再看」。