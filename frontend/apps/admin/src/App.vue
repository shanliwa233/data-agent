<script setup lang="ts">
import { BRAND } from "@insightql/ui";
</script>

<template>
  <main style="font-family: sans-serif; padding: 48px; line-height: 1.7">
    <h1>{{ BRAND }} 认证管理台</h1>
    <p>P1 交付：用户、角色、权限点、数据策略、审计查询等 8 页（见 docs/02 第 11 章）。</p>
    <p>W1 仅保留工程骨架与构建链路，未实现页面；认证中心本体在 8081，管理台数据由 <code>/api/v1</code> 提供。</p>
  </main>
</template>
