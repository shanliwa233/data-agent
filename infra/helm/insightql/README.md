# InsightQL Helm 骨架（P0 POC）

## 拓扑（3 台）

| 节点 | 角色 | 承载 |
| --- | --- | --- |
| node-1 | 网关 / 前端静态 | Ingress（`bi.text2sql.local`、`auth.idp.local`）、控制台静态资源 |
| node-2 | 应用节点 | `insightql`（BFF + 流水线 + Guard + 执行器，单副本）、`uniauth`（认证中心） |
| node-3 | 数据节点 | PostgreSQL(t2sql/uniauth)、Redis×2、MinIO、MySQL 数仓（POC 合并部署） |

LLM / vLLM 为外部 GPU 节点，不在本骨架内；平台通过 `llm_base_url` 连接。

## 资源清单

- `insightql` Deployment + Service（8080）
- `uniauth` Deployment + Service（8081）
- ConfigMap（非敏感运行参数、Guard 上限、缓存 TTL=60s）
- Ingress（双域名）
- Secret 由部署脚本从环境变量创建，键名见下；**values 与镜像中不写明文密钥**（红线 7）。

## Secret 键

| 键 | 用途 |
| --- | --- |
| `database-url` | 平台库 PG DSN（asyncpg） |
| `uniauth-db-user` / `uniauth-db-password` | 认证库账号 |
| `webhook-token` | `policy.changed` 推送校验 |
| `auth-client-secret` | OIDC 客户端密钥 |

## 部署

```bash
DATABASE_URL='postgresql+asyncpg://t2sql_owner:***@pg-t2sql:5432/t2sql' \
UNIAUTH_DB_USER=uniauth_owner UNIAUTH_DB_PASSWORD='***' \
WEBHOOK_TOKEN='***' AUTH_CLIENT_SECRET='***' \
bash scripts/deploy/poc-3node-up.sh
```

## 回滚

```bash
bash scripts/deploy/rollback-drill.sh
# 记录写入 docs/eval/w4-rollback.json；门禁：回滚完成 < 300s
```

## P0 安全边界（必须遵守）

1. 本骨架的 Guard 是**最小集**：保证「无 `row_filter` 不执行」「`deny_columns` 不进上下文」「表列白名单」；**不保证** OR / CTE / 子查询 / UNION 绕过复核（归 P1-21）。
2. 因此 **P0 环境只允许接脱敏副本或测试库，禁止接入生产数据源**；在 P1 完整 AST 复核上线前，不得放宽这一约束。
3. P0 不做结果缓存（避免缓存命中绕过权限）；§7.1 的 5min 结果缓存条目归 P1。
4. 权限缓存 TTL 硬上限 60s，`policy.changed` 到达后主动失效；本骨架不为用例通过而缓存权限结果。

## 未覆盖（P1 起）

多副本 / HPA / PodDisruptionBudget、KMS 密钥托管、镜像仓库与 GitOps 发布、观测栈独立节点池、审计 WORM 归档。
