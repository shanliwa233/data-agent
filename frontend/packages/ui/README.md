# @insightql/ui

P0-07 的视觉基线，只做「够用且统一」的组件壳，不引入第三方 UI 库。

## 使用

```ts
// 应用入口，先加载 token，再加载业务样式
import "@insightql/ui/tokens.css";
import "./styles.css";
```

```vue
<script setup lang="ts">
import { QEmptyState, QErrorState, QStatusTag, QTable } from "@insightql/ui";
</script>
```

## 约定

- 颜色、间距、圆角、字号只能取 `tokens.css` 的 `--iq-*` 变量。
- `QTable` 负责表格壳、横向滚动、空态与工具栏/页脚插槽，不负责排序、分页和数据请求。
- `QStatusTag` 的状态色固定五档：`success` / `warning` / `danger` / `info` / `neutral`。
- `QErrorState` 只展示统一错误体里的 `code` 与 `message`，不展示堆栈、SQL 或内部地址。
- 组件不读全局状态、不发请求，业务逻辑留在页面或 `packages/api`。
