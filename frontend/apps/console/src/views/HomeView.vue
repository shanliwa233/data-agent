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
</template>
