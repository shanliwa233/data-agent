<script setup lang="ts">
import { BRAND } from "@insightql/ui";
import { computed, onMounted, ref } from "vue";

import { getMe, type Me } from "./api";
import NavIcon from "./components/NavIcon.vue";
import AppsView from "./views/AppsView.vue";
import AuditView from "./views/AuditView.vue";
import OrgView from "./views/OrgView.vue";
import PoliciesView from "./views/PoliciesView.vue";
import RoleView from "./views/RoleView.vue";
import SessionsView from "./views/SessionsView.vue";
import UserView from "./views/UserView.vue";

type TabKey = "users" | "orgs" | "roles" | "apps" | "policies" | "sessions" | "audit";

interface TabMeta {
  key: TabKey;
  label: string;
  icon: string;
  sub: string;
}

/** 分组顺序与原型 left-light 侧栏一致：身份 → 接入与授权 → 安全审计。 */
const NAV: ReadonlyArray<{ group: string; items: TabMeta[] }> = [
  {
    group: "身份",
    items: [
      { key: "users", label: "用户管理", icon: "users", sub: "账号生命周期 · 组织归属 · 角色绑定 · MFA 状态" },
      { key: "orgs", label: "组织架构", icon: "build", sub: "组织层级 · 负责人 · 成员归属" },
      { key: "roles", label: "角色与权限点", icon: "shield", sub: "角色定义 · 权限点绑定 · 数据范围" },
    ],
  },
  {
    group: "接入与授权",
    items: [
      { key: "apps", label: "应用接入", icon: "key", sub: "应用注册 · 回调地址 · Scope 授权" },
      { key: "policies", label: "数据权限策略", icon: "layers", sub: "行级与列级数据授权 · 策略指纹" },
      { key: "sessions", label: "会话与登录态", icon: "eye", sub: "在线会话 · 设备 · 强制下线" },
    ],
  },
  {
    group: "安全审计",
    items: [
      { key: "audit", label: "审计日志", icon: "book2", sub: "登录、授权、策略变更全量留证" },
    ],
  },
];

const TABS = NAV.flatMap((group) => group.items);
const TAB_BY_KEY = new Map(TABS.map((item) => [item.key, item]));

const me = ref<Me | null>(null);
const active = ref<TabKey>("users");
const loading = ref(true);
const error = ref("");

const currentTab = computed(() => TAB_BY_KEY.get(active.value) ?? TABS[0]!);
const initial = computed(() =>
  (me.value?.display_name || me.value?.login_name || "未").slice(0, 1),
);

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
  <div class="shell">
    <aside class="side">
      <div class="brand">
        <span class="brand__mark">UA</span>
        <span class="brand__text">
          <b>{{ BRAND }} 认证中心</b>
          <span>统一身份认证 · 授权与审计</span>
        </span>
      </div>

      <template
        v-for="group in NAV"
        :key="group.group"
      >
        <p class="navgroup">
          {{ group.group }}
        </p>
        <nav class="nav">
          <button
            v-for="item in group.items"
            :key="item.key"
            type="button"
            class="nav__item"
            :class="{ 'nav__item--active': active === item.key }"
            @click="active = item.key"
          >
            <NavIcon :name="item.icon" />
            <span>{{ item.label }}</span>
          </button>
        </nav>
      </template>

      <p class="sidefoot">
        认证中心是唯一身份源：业务库只存 <b>sub</b>，不存账号密码；策略变更经 webhook 推送，60 秒内生效。
      </p>
    </aside>

    <div class="main">
      <header class="head">
        <div class="head__title">
          <h1>{{ currentTab.label }}</h1>
          <p class="head__sub">
            {{ currentTab.sub }}
          </p>
        </div>
        <div class="spacer" />
        <div
          v-if="me"
          class="head__user"
        >
          <span class="tag tag-ok"><i class="dot" />会话已校验</span>
          <span
            v-if="me.org_path"
            class="tag mono"
          >Org: {{ me.org_path }}</span>
          <span class="avatar">{{ initial }}</span>
          <span class="head__who">
            <b>{{ me.display_name || me.login_name }}</b>
            <span>{{ me.sub }}</span>
          </span>
          <button
            type="button"
            class="btn sm"
            @click="logout()"
          >
            <NavIcon
              name="logout"
              :size="13"
            />
            退出
          </button>
        </div>
        <span
          v-else-if="loading"
          class="muted xs"
        >正在校验会话…</span>
      </header>

      <main class="body">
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
  </div>
</template>
