<script setup lang="ts">
import { onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";

import { useSessionStore } from "@insightql/auth";
import { QStatusTag } from "@insightql/ui";

const route = useRoute();
const router = useRouter();
const session = useSessionStore();
const missing = ref("");

onMounted(async () => {
  const perm = route.query.perm;
  missing.value = typeof perm === "string" ? perm : "";
  // 从 403 回来时链接里的权限码可能是旧的，先按最新权限点判断一次
  await session.ensurePermissionsFresh();
  if (missing.value && session.hasPermission(missing.value)) {
    await router.replace("/dashboard");
  }
});
</script>

<template>
  <main class="forbidden">
    <h1>没有访问权限</h1>
    <p class="subtitle">
      当前账号未被授予该页面所需的权限点，页面不会渲染任何内容。
    </p>
    <p
      v-if="missing"
      class="code"
    >
      <QStatusTag
        tone="danger"
        :label="missing"
      />
    </p>
    <p class="hint">
      权限点由认证中心统一管理，平台不存储角色。请联系管理员在 UniAuth 中为你的角色授予该权限，
      授权后本页最多 60 秒内自动生效。
    </p>
    <div class="actions">
      <RouterLink
        class="btn"
        to="/dashboard"
      >
        回到工作台
      </RouterLink>
      <a
        class="btn btn--ghost"
        href="/"
        @click.prevent="router.back()"
      >返回上一页</a>
    </div>
  </main>
</template>

<style scoped>
.forbidden {
  max-width: 560px;
  margin: 12vh auto 0;
  padding: var(--iq-space-6);
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
  box-shadow: var(--iq-shadow-sm);
}

h1 {
  margin: 0 0 var(--iq-space-2);
  font-size: var(--iq-font-size-xl);
}

.subtitle {
  margin: 0 0 var(--iq-space-3);
  color: var(--iq-color-text-muted);
}

.code {
  margin: 0 0 var(--iq-space-3);
}

.hint {
  margin: 0 0 var(--iq-space-5);
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  line-height: 1.7;
}

.actions {
  display: flex;
  gap: var(--iq-space-3);
}

.btn {
  display: inline-block;
  border: 1px solid transparent;
  border-radius: var(--iq-radius-sm);
  padding: 9px 16px;
  background: var(--iq-color-primary);
  color: #fff;
  font-size: var(--iq-font-size-sm);
  text-decoration: none;
}

.btn--ghost {
  background: transparent;
  border-color: var(--iq-color-border-strong);
  color: var(--iq-color-text);
}
</style>