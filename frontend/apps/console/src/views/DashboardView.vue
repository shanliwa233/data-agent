<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from "vue";
import { useRouter } from "vue-router";

import { useSessionStore } from "@insightql/auth";
import { QStatusTag } from "@insightql/ui";

const router = useRouter();
const session = useSessionStore();
const refreshTick = ref(0);
let timer: number | undefined;

onMounted(async () => {
  const ok = await session.refreshSession();
  if (!ok) {
    await router.replace("/?login=required");
    return;
  }
  timer = window.setInterval(() => {
    void session.ensurePermissionsFresh().then(() => {
      refreshTick.value += 1;
    });
  }, 60_000);
});

onBeforeUnmount(() => {
  if (timer !== undefined) {
    window.clearInterval(timer);
  }
});

async function logout(): Promise<void> {
  await session.logout();
  await router.replace("/");
}
</script>

<template>
  <main class="card wide">
    <header class="row">
      <div>
        <h1>
          工作台
          <QStatusTag
            tone="success"
            label="已登录"
            dot
          />
        </h1>
        <p class="subtitle">
          {{ session.name || session.sub }} · {{ session.orgPath || "未分配组织" }}
        </p>
      </div>
      <button
        type="button"
        class="button ghost"
        @click="logout"
      >
        退出登录
      </button>
    </header>

    <section class="block">
      <h2>登录身份</h2>
      <dl class="kv">
        <dt>sub</dt>
        <dd>{{ session.sub }}</dd>
        <dt>name</dt>
        <dd>{{ session.name || "—" }}</dd>
        <dt>org_path</dt>
        <dd>{{ session.orgPath || "—" }}</dd>
        <dt>令牌存储</dt>
        <dd>访问令牌仅存内存（Pinia）；刷新令牌在 HttpOnly Cookie</dd>
      </dl>
    </section>

    <section class="block">
      <h2>权限点（{{ session.permissions.length }}）</h2>
      <p class="hint">
        来源：注册表常量；W2 起改为认证中心 /api/v1/authz/batch-check 实时返回，缓存 60s 主动重拉。
      </p>
      <ul class="chips">
        <li
          v-for="code in session.permissions"
          :key="code"
        >
          <QStatusTag
            tone="info"
            :label="code"
          />
        </li>
      </ul>
      <p class="muted">
        最近刷新第 {{ refreshTick }} 次 ·
        {{ session.permissionsLoadedAt ? new Date(session.permissionsLoadedAt).toLocaleTimeString() : "—" }}
      </p>
    </section>
  </main>
</template>
