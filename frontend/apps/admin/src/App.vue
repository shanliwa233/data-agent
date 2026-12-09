<script setup lang="ts">
import { BRAND } from "@insightql/ui";
import { onMounted, ref } from "vue";

import { getMe, type Me } from "./api";
import AppsView from "./views/AppsView.vue";
import AuditView from "./views/AuditView.vue";
import OrgView from "./views/OrgView.vue";
import PoliciesView from "./views/PoliciesView.vue";
import RoleView from "./views/RoleView.vue";
import SessionsView from "./views/SessionsView.vue";
import UserView from "./views/UserView.vue";

type TabKey = "users" | "orgs" | "roles" | "apps" | "policies" | "sessions" | "audit";

const TABS: ReadonlyArray<{ key: TabKey; label: string }> = [
  { key: "users", label: "用户" },
  { key: "orgs", label: "组织" },
  { key: "roles", label: "角色" },
  { key: "apps", label: "应用接入" },
  { key: "policies", label: "数据策略" },
  { key: "sessions", label: "会话" },
  { key: "audit", label: "审计" },
];

const me = ref<Me | null>(null);
const active = ref<TabKey>("users");
const loading = ref(true);
const error = ref("");

async function loadMe(): Promise<void> {
  loading.value = true;
  error.value = "";
  try {
    me.value = await getMe();
  } catch (exception) {
    error.value = (exception as Error).message;
  } finally {
    loading.value = false;
  }
}

async function logout(): Promise<void> {
  try {
    await fetch("/logout", { method: "POST", credentials: "include" });
  } finally {
    window.location.href = "/login?logout";
  }
}

onMounted(() => {
  void loadMe();
});
</script>

<template>
  <div class="app-shell">
    <header class="app-header">
      <div class="app-brand">
        <strong>{{ BRAND }} 认证管理台</strong>
        <span>用户 / 组织 / 角色 / 应用 / 策略 / 会话 / 审计 · 认证中心唯一身份源</span>
      </div>
      <div class="app-user">
        <template v-if="me">
          <span>{{ me.display_name || me.login_name }}（{{ me.sub }}）</span>
          <span class="mono">{{ me.org_path }}</span>
          <button
            class="btn"
            @click="logout()"
          >
            退出
          </button>
        </template>
        <span
          v-else-if="loading"
          class="muted"
        >正在校验会话…</span>
      </div>
    </header>

    <nav class="app-tabs">
      <button
        v-for="tab in TABS"
        :key="tab.key"
        class="app-tab"
        :class="{ 'is-active': active === tab.key }"
        @click="active = tab.key"
      >
        {{ tab.label }}
      </button>
    </nav>

    <main class="app-main">
      <p
        v-if="error"
        class="notice notice-error"
      >
        {{ error }}
        <a
          class="btn-link login-link"
          href="/login"
        >去登录</a>
      </p>

      <template v-else-if="me && !me.admin">
        <p class="notice notice-warn">
          当前账号（{{ me.sub }}）没有 <code class="mono">text2sql:admin</code> 权限点，不能进入管理台。
          如需管理权限，请联系平台管理员在「角色」页授予。
        </p>
      </template>

      <template v-else-if="me">
        <UserView v-if="active === 'users'" />
        <OrgView v-else-if="active === 'orgs'" />
        <RoleView v-else-if="active === 'roles'" />
        <AppsView v-else-if="active === 'apps'" />
        <SessionsView v-else-if="active === 'sessions'" />
        <AuditView v-else-if="active === 'audit'" />
        <PoliciesView v-else />
      </template>

      <p
        v-else-if="!loading"
        class="empty"
      >
        会话失效，请重新登录
      </p>
    </main>
  </div>
</template>