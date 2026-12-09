## 变更说明

- WBS：P0-xx
- 一句话说明改了什么：
- 影响服务：uniauth / insightql / frontend / infra / docs
- 关联契约或文档章节：

## 验证

- [ ] 本地命令与真实输出已贴在本段（不写“应该可以”）
- [ ] 新增/修改逻辑有单测；权限回归、注入用例未放宽
- [ ] 迁移从空库可重建；COMMENT 自检通过
- [ ] 端到端主链路（登录 → 问数 → 结果 → 审计）可跑通，或说明为何本周不涉及

```text
# 粘贴关键命令输出
```

## 红线自检

- [ ] 平台库未新增 `user` / `role` / `permission` 表；登录仍 302 到认证中心
- [ ] 权限判断只走 `authz.check` / `batch-check`，业务分支无硬编码角色名
- [ ] 执行 SQL 前已取得 `row_filter`、`deny_columns`、`policy_hash`；无权限列未进 Prompt
- [ ] SQL 只读、单语句、强制 LIMIT、30s 超时、200 万行熔断
- [ ] Token 未进 `localStorage` / `sessionStorage`；代码、日志、Prompt 无明文凭据
- [ ] 审计 append-only，走 outbox + relay；未写进 Loki
- [ ] Prompt 只从模板库 Jinja2 `StrictUndefined` 渲染；代码内无 Prompt 文本
- [ ] 指标标签无 `user_id` / `query_id` / `trace_id`
- [ ] 未引入 Gradle；未手改生成的 OpenAPI 类型

## 数据、迁移与审计

- 迁移版本：无 / Vx / 000x
- 是否改变数据可见范围（`row_filter` / `deny_columns` / `policy_hash`）：
- 新增审计事件与字段：
- 对账口径是否同步：

## 上线与回滚

- 上线顺序：
- 回滚步骤：
- 需要人工确认的外部依赖（KMS、数据源、模型服务）：
