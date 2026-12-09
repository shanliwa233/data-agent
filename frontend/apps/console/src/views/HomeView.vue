<script setup lang="ts">
import { onMounted, ref } from "vue";
import { useRouter } from "vue-router";

import { API_BASE } from "@insightql/api";
import { useSessionStore } from "@insightql/auth";

const router = useRouter();
const session = useSessionStore();
const checking = ref(true);
const notice = ref("");

const loginHref = `${API_BASE}/oauth/login`;

onMounted(async () => {
  const params = new URLSearchParams(window.location.search);
  const login = params.get("login");
  if (login === "denied") {
    notice.value = "登录被取消或被认证中心拒绝";
  }
  if (login === "required") {
    notice.value = "登录状态已失效，请重新登录";
  }
  const ok = await session.refreshSession();
  checking.value = false;
  if (ok) {
    await router.replace("/dashboard");
  }
});
</script>

<template>
  <div class="home">
    <main class="card">
      <h1>InsightQL</h1>
      <p class="subtitle">
        用一句话问数：可信、可治理、可运营。
      </p>
      <p
        v-if="notice"
        class="notice"
        role="status"
      >
        {{ notice }}
      </p>
      <p
        v-if="checking"
        class="muted"
      >
        正在检查登录状态…
      </p>
      <a
        v-else
        class="button"
        :href="loginHref"
      >使用企业账号登录</a>
      <p class="hint">
        登录将由认证中心（Spring Authorization Server）完成，本站不提供账号密码表单。
      </p>
    </main>
  </div>
</template>

<style scoped>
.home {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
  padding: var(--iq-space-6) var(--iq-space-4);
}

.card {
  width: min(480px, 100%);
  padding: var(--iq-space-6);
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-lg);
  background: var(--iq-color-surface);
  box-shadow: var(--iq-shadow-md);
}

h1 {
  margin: 0 0 var(--iq-space-2);
  font-size: var(--iq-font-size-2xl);
}

.subtitle {
  margin: 0 0 var(--iq-space-5);
  color: var(--iq-color-text-muted);
}

.notice {
  margin: 0 0 var(--iq-space-4);
  padding: 10px 12px;
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-warning-soft);
  color: var(--iq-color-warning);
  font-size: var(--iq-font-size-sm);
}

.muted,
.hint {
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  line-height: 1.6;
}

.hint {
  margin: var(--iq-space-4) 0 0;
}

.button {
  display: inline-block;
  padding: 12px 20px;
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-primary);
  color: #fff;
  font-size: var(--iq-font-size-md);
  text-decoration: none;
}

.button:hover {
  background: var(--iq-color-primary-strong);
}
</style>