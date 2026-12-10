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
    <div class="forbidden__icon">
      !
    </div>
    <h1>没有访问权限</h1>
    <p class="forbidden__sub">
      当前账号未被授予该页面所需的权限点，页面不会渲染任何内容。
    </p>
    <p
      v-if="missing"
      class="forbidden__code"
    >
      <QStatusTag
        tone="danger"
        :label="missing"
      />
    </p>
    <p class="forbidden__hint">
      权限点由认证中心统一管理，平台不存储角色。请联系管理员在 UniAuth 中为你的角色授予该权限，
      授权后本页最多 60 秒内自动生效。
    </p>
    <div class="forbidden__actions">
      <RouterLink
        class="btn pri"
        to="/dashboard"
      >
        回到工作台
      </RouterLink>
      <a
        class="btn"
        href="/"
        @click.prevent="router.back()"
      >返回上一页</a>
    </div>
  </main>
</template>

<style scoped>
.forbidden {
  max-width: 520px;
  margin: 12vh auto 0;
  padding: 26px 28px;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-lg);
  background: var(--iq-color-surface);
  text-align: center;
}

.forbidden__icon {
  display: grid;
  width: 38px;
  height: 38px;
  margin: 0 auto 14px;
  border: 1px solid #fecaca;
  border-radius: 50%;
  background: #fef2f2;
  color: var(--iq-color-danger);
  font-size: 18px;
  font-weight: 600;
  place-items: center;
}

h1 {
  margin: 0 0 6px;
  font-size: 17px;
  font-weight: 600;
}

.forbidden__sub {
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: 12px;
  line-height: 1.7;
}

.forbidden__code {
  margin: 12px 0 0;
}

.forbidden__hint {
  margin: 14px 0 18px;
  padding: 10px 12px;
  border: 1px solid var(--iq-color-border-soft);
  border-radius: var(--iq-radius-sm);
  background: #fbfcfd;
  color: var(--iq-color-text-muted);
  font-size: 10.5px;
  line-height: 1.75;
  text-align: left;
}

.forbidden__actions {
  display: flex;
  justify-content: center;
  gap: 8px;
}

.forbidden__actions a {
  text-decoration: none;
}
</style>
