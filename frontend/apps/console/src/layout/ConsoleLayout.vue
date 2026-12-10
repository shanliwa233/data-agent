<script setup lang="ts">
import { computed } from "vue";
import { RouterLink, RouterView, useRoute, useRouter } from "vue-router";

import { authEndSessionUrl, useSessionStore } from "@insightql/auth";
import { BRAND } from "@insightql/ui";

import NavIcon from "../components/NavIcon.vue";

const route = useRoute();
const router = useRouter();
const session = useSessionStore();

/** 分组顺序与原型侧栏一致；分组名写在路由 meta.group 里，菜单仍由路由表生成。 */
const NAV_GROUPS = ["工作区", "知识与语义", "模型与提示", "质量与治理", "运行与观测"] as const;

interface NavItem {
  path: string;
  title: string;
  icon: string;
  order: number;
}

const navGroups = computed(() =>
  NAV_GROUPS.map((group) => ({
    group,
    items: router
      .getRoutes()
      .filter((item) => item.meta.nav === true && item.meta.group === group)
      .filter((item) => {
        const perm = item.meta.perm;
        return typeof perm !== "string" || session.hasPermission(perm);
      })
      .map<NavItem>((item) => ({
        path: item.path,
        title: String(item.meta.title ?? item.path),
        icon: String(item.meta.icon ?? "grid"),
        order: Number(item.meta.navOrder ?? 99),
      }))
      .sort((left, right) => left.order - right.order),
  })).filter((group) => group.items.length > 0),
);

const initial = computed(() => (session.name || "未").slice(0, 1));

function isActive(path: string): boolean {
  if (path === "/dashboard") {
    return route.path === path;
  }
  return route.path === path || route.path.startsWith(`${path}/`);
}

async function logout(): Promise<void> {
  try {
    await session.logout();
  } finally {
    // 只吊销令牌不会结束认证中心的浏览器会话，再点「企业账号登录」会被静默放行；
    // 所以最后一步必须整页跳到认证中心 end-session（放 finally：令牌过期也要能退干净）。
    window.location.assign(authEndSessionUrl(window.location.origin));
  }
}
</script>

<template>
  <div class="shell">
    <aside class="sidebar">
      <div class="brand">
        <span class="brand__mark">IQ</span>
        <span class="brand__text">
          <b>{{ BRAND }}</b>
          <span>Text2SQL 数据问答平台</span>
        </span>
      </div>

      <template
        v-for="group in navGroups"
        :key="group.group"
      >
        <p class="navgroup">
          {{ group.group }}
        </p>
        <nav class="nav">
          <RouterLink
            v-for="item in group.items"
            :key="item.path"
            :to="item.path"
            class="nav__item"
            :class="{ 'nav__item--active': isActive(item.path) }"
          >
            <NavIcon :name="item.icon" />
            <span>{{ item.title }}</span>
          </RouterLink>
        </nav>
      </template>

      <p class="sidefoot">
        身份与权限由<b>统一认证中心</b>统一签发，本平台不存储密码，所有鉴权走 /api/v1/authz 接口。
      </p>
    </aside>

    <div class="main">
      <header class="head">
        <div class="head__title">
          <h1>{{ String(route.meta.title ?? "") }}</h1>
          <p
            v-if="route.meta.sub"
            class="head__sub"
          >
            {{ String(route.meta.sub) }}
          </p>
        </div>
        <div class="spacer" />
        <div class="head__user">
          <span
            v-if="session.policyHash"
            class="tag n mono"
            :title="`策略指纹 ${session.policyHash}`"
          >policy {{ session.policyHash }}</span>
          <span class="tag g"><i class="dot" />认证中心已授权</span>
          <span
            v-if="session.orgPath"
            class="tag n"
          >Org: {{ session.orgPath }}</span>
          <span class="avatar">{{ initial }}</span>
          <span class="head__who">
            <b>{{ session.name || "未登录" }}</b>
            <span>{{ session.sub || "未分配账号" }}</span>
          </span>
          <button
            type="button"
            class="btn sm head__logout"
            title="退出登录"
            @click="logout"
          >
            <NavIcon
              name="logout"
              :size="13"
            />
            退出
          </button>
        </div>
      </header>

      <main
        class="body"
        :class="{ 'body--flush': route.meta.flush === true }"
      >
        <RouterView />
      </main>
    </div>
  </div>
</template>

<style scoped>
.shell {
  display: grid;
  grid-template-columns: 236px minmax(0, 1fr);
  height: 100vh;
  overflow: hidden;
  background: var(--iq-color-bg);
}

/* ---------- 侧栏 ---------- */
.sidebar {
  display: flex;
  flex-direction: column;
  padding: 12px 10px 24px;
  overflow: auto;
  border-right: 1px solid var(--iq-side-border);
  background: var(--iq-side-bg);
  color: var(--iq-side-text);
}

.brand {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 4px 6px 12px;
}

.brand__mark {
  display: grid;
  place-items: center;
  width: 27px;
  height: 27px;
  border-radius: 8px;
  background: var(--iq-gradient-brand);
  box-shadow: 0 3px 10px rgba(99, 102, 241, 0.35);
  color: #fff;
  font-size: var(--iq-font-size-xs);
  font-weight: 700;
}

.brand__text {
  display: flex;
  flex-direction: column;
  line-height: 1.3;
}

.brand__text b {
  color: #fff;
  font-size: var(--iq-font-size-md);
  letter-spacing: 0.2px;
}

.brand__text span {
  color: #64748b;
  font-size: 10px;
  letter-spacing: 0.06em;
}

.navgroup {
  margin: 13px 0 3px;
  padding: 0 9px;
  color: var(--iq-side-group);
  font-size: 10px;
  letter-spacing: 0.1em;
  text-transform: uppercase;
}

.nav {
  display: flex;
  flex-direction: column;
  margin-bottom: 1px;
}

.nav__item {
  display: flex;
  align-items: center;
  gap: 9px;
  margin-bottom: 1px;
  padding: 7px 9px;
  border-radius: var(--iq-radius-sm);
  color: var(--iq-side-text);
  font-size: 12.5px;
  text-decoration: none;
  transition: background 0.12s, color 0.12s;
}

.nav__item :deep(svg) {
  flex: 0 0 auto;
  opacity: 0.75;
}

.nav__item:hover {
  background: var(--iq-side-hover);
  color: #fff;
}

.nav__item--active {
  background: var(--iq-side-active);
  box-shadow: inset 2px 0 0 #6366f1;
  color: #fff;
}

.nav__item--active :deep(svg) {
  color: var(--iq-side-accent);
  opacity: 1;
}

.sidefoot {
  margin: 16px 0 0;
  padding: 10px;
  border-radius: 8px;
  background: var(--iq-side-foot-bg);
  color: var(--iq-side-muted);
  font-size: 10.5px;
  line-height: 1.55;
}

.sidefoot b {
  color: #c7d2fe;
}

/* ---------- 右侧主区 ---------- */
.main {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  background: var(--iq-color-bg);
}

.head {
  z-index: 30;
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 12px;
  padding: 12px 22px;
  border-bottom: 1px solid var(--iq-color-border);
  background: rgba(255, 255, 255, 0.9);
  backdrop-filter: blur(10px);
}

.head__title h1 {
  margin: 0;
  font-size: 15.5px;
  font-weight: 650;
  letter-spacing: 0.2px;
}

.head__sub {
  margin: 2px 0 0;
  color: var(--iq-color-text-muted);
  font-size: 11.5px;
}

.spacer {
  flex: 1;
}

.head__user {
  display: flex;
  align-items: center;
  gap: 9px;
}

.head__who {
  display: flex;
  flex-direction: column;
  line-height: 1.3;
}

.head__who b {
  font-size: var(--iq-font-size-sm);
}

.head__who span {
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.head__logout {
  margin-left: 2px;
}

.body {
  flex: 1;
  min-height: 0;
  padding: 18px 22px 56px;
  overflow: auto;
}

/* 对话页按原型 body.flush：去掉页面内边距，让三栏各自滚动 */
.body--flush {
  display: flex;
  padding: 0;
  overflow: hidden;
}

@media (max-width: 1100px) {
  .head__user .tag {
    display: none;
  }
}

@media (max-width: 900px) {
  .shell {
    grid-template-columns: 1fr;
    height: auto;
  }

  .sidebar {
    flex-direction: row;
    align-items: center;
    gap: 12px;
    padding: 8px 12px;
    overflow-x: auto;
  }

  .brand {
    padding: 0;
  }

  .brand__text span,
  .navgroup,
  .sidefoot {
    display: none;
  }

  .nav {
    flex-direction: row;
    gap: 4px;
  }

  .main {
    min-height: 0;
  }

  .body {
    padding: 14px;
  }

  .body--flush {
    padding: 0;
  }

  .head {
    position: sticky;
    top: 0;
    padding: 10px 14px;
  }
}
</style>
