<script setup lang="ts">
import { computed, ref } from "vue";
import { RouterView } from "vue-router";

import { siblingOrigin, useSessionStore } from "@insightql/auth";
import { QStatusTag } from "@insightql/ui";

const session = useSessionStore();
const drawerOpen = ref(false);

/** 认证中心控制台地址：只用于「去哪儿申请」，不参与任何权限判定。 */
const AUTH_CONSOLE_URL: string =
  (import.meta.env.VITE_AUTH_CONSOLE_URL as string | undefined) ?? siblingOrigin(1);

const denied = computed(() => session.permissionChecks.filter((item) => !item.allowed));

function openDrawer(): void {
  drawerOpen.value = true;
}

function dismiss(): void {
  session.error = "";
  session.deniedPermission = "";
  drawerOpen.value = false;
}
</script>

<template>
  <div class="app-root">
    <p
      v-if="session.error"
      class="app-banner"
      role="alert"
    >
      <span>{{ session.error }}</span>
      <span class="banner__actions">
        <button
          v-if="session.deniedPermission"
          type="button"
          class="link"
          @click="openDrawer"
        >
          查看缺失权限
        </button>
        <button
          type="button"
          class="link"
          @click="dismiss"
        >
          关闭
        </button>
      </span>
    </p>

    <RouterView />

    <div
      v-if="drawerOpen"
      class="drawer-mask"
      role="presentation"
      @click.self="drawerOpen = false"
    >
      <aside
        class="drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="perm-drawer-title"
      >
        <header class="drawer__head">
          <h2 id="perm-drawer-title">
            缺失的权限点
          </h2>
          <button
            type="button"
            class="icon"
            aria-label="关闭"
            @click="drawerOpen = false"
          >
            ×
          </button>
        </header>

        <p class="drawer__hint">
          权限点由认证中心统一管理，平台不存储角色。请把下面的权限码发给管理员，
          在 UniAuth 中授予后最多 60 秒生效，无需重新登录。
        </p>

        <div class="drawer__row">
          <span class="drawer__label">本次被拒</span>
          <QStatusTag
            v-if="session.deniedPermission"
            tone="danger"
            :label="session.deniedPermission"
          />
          <span v-else>—</span>
        </div>

        <div class="drawer__row">
          <span class="drawer__label">策略版本</span>
          <code>{{ session.policyHash || "—" }}</code>
        </div>

        <p class="drawer__label">
          当前未授予（{{ denied.length }}）
        </p>
        <ul class="drawer__list">
          <li
            v-for="item in denied"
            :key="item.code"
          >
            <code>{{ item.code }}</code>
          </li>
          <li v-if="!denied.length">
            没有未授予的权限点，可能是数据范围被拒绝，而非权限点缺失。
          </li>
        </ul>

        <footer class="drawer__foot">
          <a
            class="btn btn--ghost"
            :href="AUTH_CONSOLE_URL"
            target="_blank"
            rel="noreferrer"
          >
            打开认证中心
          </a>
          <button
            type="button"
            class="btn"
            @click="drawerOpen = false"
          >
            知道了
          </button>
        </footer>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.app-root {
  min-height: 100vh;
}

.app-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--iq-space-3);
  margin: 0;
  padding: 8px 16px;
  background: var(--iq-color-danger-soft);
  color: var(--iq-color-danger);
  font-size: var(--iq-font-size-sm);
}

.banner__actions {
  display: flex;
  gap: var(--iq-space-3);
}

.link {
  border: 0;
  padding: 0;
  background: none;
  color: inherit;
  font-size: inherit;
  text-decoration: underline;
  cursor: pointer;
}

.drawer-mask {
  position: fixed;
  inset: 0;
  z-index: 30;
  display: flex;
  justify-content: flex-end;
  background: rgba(15, 23, 42, 0.35);
}

.drawer {
  display: flex;
  flex-direction: column;
  gap: var(--iq-space-3);
  width: min(420px, 100%);
  height: 100%;
  padding: var(--iq-space-5);
  overflow-y: auto;
  background: var(--iq-color-surface);
  box-shadow: var(--iq-shadow-md);
}

.drawer__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.drawer__head h2 {
  margin: 0;
  font-size: var(--iq-font-size-lg);
}

.drawer__hint {
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  line-height: 1.7;
}

.drawer__row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--iq-space-3);
  padding: var(--iq-space-2) 0;
  border-bottom: 1px dashed var(--iq-color-border);
  font-size: var(--iq-font-size-sm);
}

.drawer__label {
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
}

.drawer__list {
  margin: 0;
  padding: 0 0 0 2px;
  list-style: none;
  font-size: var(--iq-font-size-sm);
  line-height: 2;
}

.drawer__foot {
  display: flex;
  justify-content: flex-end;
  gap: var(--iq-space-2);
  margin-top: auto;
  padding-top: var(--iq-space-3);
}

.btn {
  border: 1px solid transparent;
  border-radius: var(--iq-radius-sm);
  padding: 8px 16px;
  background: var(--iq-color-primary);
  color: #fff;
  font-size: var(--iq-font-size-sm);
  text-decoration: none;
  cursor: pointer;
}

.btn--ghost {
  background: transparent;
  border-color: var(--iq-color-border-strong);
  color: var(--iq-color-text);
}

.icon {
  border: 0;
  background: none;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xl);
  line-height: 1;
  cursor: pointer;
}
</style>