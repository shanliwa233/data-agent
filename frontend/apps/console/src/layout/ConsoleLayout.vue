<script setup lang="ts">
import { computed } from "vue";
import { RouterLink, RouterView, useRoute, useRouter } from "vue-router";

import { useSessionStore } from "@insightql/auth";
import { BRAND } from "@insightql/ui";

const route = useRoute();
const router = useRouter();
const session = useSessionStore();

/** 菜单只由路由表 + 权限点生成，不手写第二份（frontend/AGENTS.md §3）。 */
const navItems = computed(() =>
  router
    .getRoutes()
    .filter((item) => item.meta.nav === true && item.path !== "/")
    .filter((item) => {
      const perm = item.meta.perm;
      return typeof perm !== "string" || session.hasPermission(perm);
    })
    .map((item) => ({ path: item.path, title: String(item.meta.title ?? item.path) })),
);

async function logout(): Promise<void> {
  await session.logout();
  await router.replace("/");
}
</script>

<template>
  <div class="shell">
    <aside class="sidebar">
      <div class="brand">
        <span class="brand__mark">IQ</span>
        <span class="brand__name">{{ BRAND }}</span>
      </div>
      <nav class="nav">
        <RouterLink
          v-for="item in navItems"
          :key="item.path"
          :to="item.path"
          class="nav__item"
          :class="{ 'nav__item--active': route.path === item.path }"
        >
          {{ item.title }}
        </RouterLink>
      </nav>
      <p class="sidebar__foot">
        权限点由认证中心实时下发，缓存 60s
      </p>
    </aside>

    <div class="main">
      <header class="topbar">
        <div>
          <p class="topbar__title">
            {{ String(route.meta.title ?? "") }}
          </p>
          <p class="topbar__meta">
            {{ session.name || session.sub || "未登录" }} · {{ session.orgPath || "未分配组织" }}
          </p>
        </div>
        <div class="topbar__actions">
          <span
            v-if="session.policyHash"
            class="topbar__hash"
            :title="`策略指纹 ${session.policyHash}`"
          >policy {{ session.policyHash }}</span>
          <button
            type="button"
            class="btn btn--ghost"
            @click="logout"
          >
            退出登录
          </button>
        </div>
      </header>

      <main class="content">
        <RouterView />
      </main>
    </div>
  </div>
</template>

<style scoped>
.shell {
  display: grid;
  grid-template-columns: 216px minmax(0, 1fr);
  min-height: 100vh;
  background: var(--iq-color-bg);
}

.sidebar {
  display: flex;
  flex-direction: column;
  gap: var(--iq-space-5);
  padding: var(--iq-space-5) var(--iq-space-3);
  background: #0a1120;
  color: #cbd5e1;
}

.brand {
  display: flex;
  align-items: center;
  gap: var(--iq-space-2);
  padding: 0 var(--iq-space-2);
}

.brand__mark {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  background: linear-gradient(135deg, #6366f1, #22d3ee);
  color: #fff;
  font-size: var(--iq-font-size-xs);
  font-weight: 700;
}

.brand__name {
  color: #f8fafc;
  font-size: var(--iq-font-size-md);
  font-weight: 600;
  letter-spacing: 0.02em;
}

.nav {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.nav__item {
  padding: 9px var(--iq-space-3);
  border-radius: var(--iq-radius-sm);
  color: #94a3b8;
  font-size: var(--iq-font-size-sm);
  text-decoration: none;
}

.nav__item:hover {
  background: #131e33;
  color: #e2e8f0;
}

.nav__item--active {
  background: #1a2840;
  color: #fff;
  font-weight: 600;
}

.sidebar__foot {
  margin: auto 0 0;
  padding: 0 var(--iq-space-3);
  color: #64748b;
  font-size: 11px;
  line-height: 1.5;
}

.main {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--iq-space-4);
  padding: var(--iq-space-4) var(--iq-space-6);
  border-bottom: 1px solid var(--iq-color-border);
  background: var(--iq-color-surface);
}

.topbar__title {
  margin: 0;
  font-size: var(--iq-font-size-lg);
  font-weight: 600;
}

.topbar__meta {
  margin: 2px 0 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.topbar__actions {
  display: flex;
  align-items: center;
  gap: var(--iq-space-3);
}

.topbar__hash {
  padding: 3px 8px;
  border-radius: var(--iq-radius-pill);
  background: var(--iq-color-neutral-soft);
  color: var(--iq-color-neutral);
  font-family: var(--iq-font-mono);
  font-size: 11px;
}

.content {
  padding: var(--iq-space-5) var(--iq-space-6) var(--iq-space-7);
}

.btn {
  border: 1px solid transparent;
  border-radius: var(--iq-radius-sm);
  padding: 8px 14px;
  background: var(--iq-color-primary);
  color: #fff;
  font-size: var(--iq-font-size-sm);
  cursor: pointer;
}

.btn:hover {
  background: var(--iq-color-primary-strong);
}

.btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.btn--ghost {
  background: transparent;
  border-color: var(--iq-color-border-strong);
  color: var(--iq-color-text);
}

.btn--ghost:hover {
  background: var(--iq-color-surface-muted);
}

@media (max-width: 900px) {
  .shell {
    grid-template-columns: 1fr;
  }

  .sidebar {
    flex-direction: row;
    align-items: center;
    gap: var(--iq-space-4);
    padding: var(--iq-space-3) var(--iq-space-4);
  }

  .sidebar__foot {
    display: none;
  }

  .content {
    padding: var(--iq-space-4);
  }
}
</style>