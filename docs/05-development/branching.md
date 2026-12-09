# 分支策略（P0-01）

仓库用 trunk-based，`master` 是唯一长期分支，也是唯一集成与发布来源。

## 分支命名

| 类型 | 命名 | 示例 |
| --- | --- | --- |
| 功能 | `feat/<WBS>-<slug>` | `feat/P0-08-contract-freeze` |
| 修复 | `fix/<WBS>-<slug>` | `fix/P0-04-audit-revoke` |
| 工程/基础设施 | `chore/<scope>-<slug>` | `chore/ci-pg17-smoke` |
| 文档 | `docs/<scope>-<slug>` | `docs/p0-w1-report` |

- 分支从最新 `master` 切出，生命周期按一个 WBS 任务或一个可独立回滚的改动控制，原则上不超过 3 天。
- 不设长期 `develop`、`release/*`；发布用 tag（如 `p0-w1`），需要补丁时从 tag 切 `fix/*`，合回 `master` 后重新打 tag。
- 跨服务改动拆成两个 PR，并在 PR 描述写清上线顺序（认证中心先做向后兼容，平台后发）。

## 合并规则

- `master` 保护：禁止直接 push，必须 PR；CI 四个 job 全绿 + 至少 1 名 reviewer 通过。
- 合并用 squash，PR 标题即最终提交信息，必须符合 Conventional Commits：`feat(uniauth): ...`、`fix(insightql): ...`、`chore(infra): ...`、`docs: ...`。
- PR 只做一件事；超过 400 行有效 diff 需要说明为什么不能拆。
- 合并前分支必须与 `master` 同步；冲突在分支内解决，不在 `master` 上解。
- 迁移脚本一旦合并进 `master` 即视为已发布，只能追加新版本，不能改历史版本。

## 发布与回滚

- 每个 W 结束打一个轻量 tag（`p0-w1`、`p0-w2`），tag 指向通过验收的 `master` 提交。
- 回滚优先回退应用版本，不自动回退数据库；迁移的回滚脚本必须随迁移一起评审。
- 认证中心与平台的上线顺序、回滚顺序写在 PR 的「上线/回滚」段，缺这段不合并。
