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

/**
 * 同机其他端的快捷入口：三段服务分别跑在不同端口，用当前页面的 host 拼出来，
 * 换机器 / 换域名都不用改代码；部署到统一域名时可用环境变量覆盖。
 */
function siblingUrl(port: number, override?: string): string {
  if (override) {
    return override;
  }
  return `${window.location.protocol}//${window.location.hostname}:${port}`;
}

const entries = [
  {
    label: "小程序端",
    desc: "移动端问数（H5 / 微信小程序）",
    href: siblingUrl(5175, import.meta.env.VITE_MINI_URL),
  },
  {
    label: "统一认证",
    desc: "账号、角色与数据范围管理台",
    href: siblingUrl(5174, import.meta.env.VITE_AUTH_ADMIN_URL),
  },
];

onMounted(async () => {
  const params = new URLSearchParams(window.location.search);
  const login = params.get("login");
  if (login === "denied") {
    notice.value = "登录被取消或被认证中心拒绝";
  }
  if (login === "required") {
    notice.value = "登录状态已失效，请重新登录";
  }
  if (login === "failed") {
    notice.value = "登录没有完成：认证中心没能签发会话，请再试一次；连续失败请联系管理员";
  }
  const ok = await session.refreshSession();
  checking.value = false;
  if (ok) {
    await router.replace("/dashboard");
  }
});
</script>

<template>
  <div class="auth">
    <aside class="auth__left">
      <div class="grid-bg" />
      <div class="auth__brand">
        <span class="auth__logo">IQ</span>
        <div>
          <strong>InsightQL</strong>
          <span>Text2SQL 数据问答平台</span>
        </div>
      </div>

      <div class="auth__pitch">
        <p class="auth__headline">
          一句话问数，<br>可信、可治理、可运营。
        </p>
        <p class="auth__desc">
          语义层统一口径 · 权限在生成前注入 · 全量问数与授权审计。业务系统不再各自维护账号。
        </p>
        <div class="auth__tags">
          <span class="tag v">OIDC 1.0</span>
          <span class="tag v">行级数据授权</span>
          <span class="tag v">RBAC + ABAC</span>
          <span class="tag v">全量审计</span>
        </div>
      </div>

      <p class="auth__foot">
        © 2026 InsightQL · 仅限内部员工访问，所有问数与登录行为将被记录并审计
      </p>
    </aside>

    <main class="auth__right">
      <div class="auth__form">
        <div class="auth__chips">
          <span class="tag n">应用：InsightQL</span>
          <span class="tag g">SSO 回调已校验</span>
        </div>
        <h2>登录以继续</h2>
        <p class="auth__lead">
          使用企业账号登录，将授权 <b>InsightQL</b> 获取 openid、profile、text2sql.read
        </p>

        <p
          v-if="notice"
          class="auth__notice"
          role="status"
        >
          {{ notice }}
        </p>
        <p
          v-if="checking"
          class="auth__checking"
        >
          正在检查登录状态…
        </p>
        <a
          v-else
          class="btn pri auth__submit"
          :href="loginHref"
        >使用企业账号登录</a>

        <p class="auth__hint">
          登录由认证中心（Spring Authorization Server）完成，本站不提供账号密码表单，也不保存密码。
          连续 5 次失败将锁定 30 分钟。
        </p>

        <div class="auth__entries">
          <p class="auth__entries-title">
            其他入口
          </p>
          <a
            v-for="entry in entries"
            :key="entry.href"
            class="auth__entry"
            :href="entry.href"
            target="_blank"
            rel="noopener"
          >
            <span class="auth__entry-name">{{ entry.label }}<span class="auth__entry-arrow">↗</span></span>
            <span class="auth__entry-desc">{{ entry.desc }}</span>
          </a>
        </div>
      </div>
    </main>
  </div>
</template>

<style scoped>
.auth {
  display: grid;
  grid-template-columns: 1.05fr 0.95fr;
  min-height: 100vh;
  background: #fff;
}

.auth__left {
  position: relative;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  padding: 44px 48px;
  background: radial-gradient(1200px 600px at 10% 0%, #1e3a8a 0%, #0b1220 55%, #070d18 100%);
  color: #dbeafe;
}

.grid-bg {
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(rgb(148 163 184 / 7%) 1px, transparent 1px),
    linear-gradient(90deg, rgb(148 163 184 / 7%) 1px, transparent 1px);
  background-size: 34px 34px;
  mask-image: radial-gradient(600px 400px at 30% 20%, #000, transparent);
}

.auth__brand {
  position: relative;
  display: flex;
  align-items: center;
  gap: 9px;
}

.auth__logo {
  display: grid;
  width: 30px;
  height: 30px;
  border-radius: 9px;
  background: linear-gradient(135deg, #6366f1, #22d3ee);
  color: #fff;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.02em;
  place-items: center;
  box-shadow: 0 4px 12px rgb(99 102 241 / 35%);
}

.auth__brand strong {
  display: block;
  color: #fff;
  font-size: 13.5px;
  font-weight: 600;
}

.auth__brand span {
  color: #7c9bc7;
  font-size: 10px;
}

.auth__pitch {
  position: relative;
  margin-top: auto;
}

.auth__headline {
  margin: 0;
  color: #e8f0ff;
  font-size: 24px;
  font-weight: 600;
  line-height: 1.5;
  letter-spacing: -0.3px;
}

.auth__desc {
  max-width: 420px;
  margin: 12px 0 0;
  color: #93b4dc;
  font-size: 12px;
  line-height: 1.85;
}

.auth__tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 22px;
}

.auth__tags .tag {
  border-color: rgb(96 165 250 / 30%);
  background: rgb(59 130 246 / 14%);
  color: #93c5fd;
}

.auth__foot {
  position: relative;
  margin: 34px 0 0;
  color: #4f6d92;
  font-size: 10.5px;
}

.auth__right {
  display: grid;
  padding: 40px;
  place-items: center;
}

.auth__form {
  width: 100%;
  max-width: 356px;
}

.auth__chips {
  display: flex;
  gap: 8px;
  margin-bottom: 16px;
}

.auth__form h2 {
  margin: 0 0 6px;
  color: var(--iq-color-text);
  font-size: 21px;
  font-weight: 600;
  letter-spacing: -0.2px;
}

.auth__lead {
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: 12px;
  line-height: 1.7;
}

.auth__lead b {
  color: #334155;
  font-weight: 600;
}

.auth__notice {
  margin: 16px 0 0;
  padding: 9px 11px;
  border: 1px solid #fde68a;
  border-radius: var(--iq-radius-sm);
  background: #fffbeb;
  color: var(--iq-color-warning);
  font-size: 11.5px;
}

.auth__checking {
  margin: 20px 0 0;
  color: var(--iq-color-text-faint);
  font-size: 11.5px;
}

.auth__submit {
  width: 100%;
  height: 38px;
  margin-top: 20px;
  font-size: 13px;
  text-decoration: none;
}

.auth__hint {
  margin: 18px 0 0;
  padding-top: 16px;
  border-top: 1px solid var(--iq-color-border-soft);
  color: var(--iq-color-text-faint);
  font-size: 10.5px;
  line-height: 1.75;
}

.auth__entries {
  margin-top: 16px;
}

.auth__entries-title {
  margin: 0 0 8px;
  color: var(--iq-color-text-faint);
  font-size: 10.5px;
  letter-spacing: 0.04em;
}

.auth__entry {
  display: block;
  padding: 9px 11px;
  border: 1px solid var(--iq-color-border-soft);
  border-radius: var(--iq-radius-sm);
  color: var(--iq-color-text);
  text-decoration: none;
  transition:
    border-color 0.15s ease,
    background 0.15s ease;
}

.auth__entry + .auth__entry {
  margin-top: 8px;
}

.auth__entry:hover {
  border-color: #c7d2fe;
  background: #f8fafc;
}

.auth__entry-name {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  font-weight: 600;
}

.auth__entry-arrow {
  color: #94a3b8;
  font-size: 11px;
  font-weight: 400;
}

.auth__entry-desc {
  display: block;
  margin-top: 2px;
  color: var(--iq-color-text-faint);
  font-size: 10.5px;
  line-height: 1.6;
}

@media (max-width: 900px) {
  .auth {
    grid-template-columns: 1fr;
  }

  .auth__left {
    padding: 28px;
  }

  .auth__pitch {
    margin-top: 24px;
  }

  .auth__headline {
    font-size: 20px;
  }

  .auth__foot {
    margin-top: 22px;
  }

  .auth__right {
    padding: 28px 24px 40px;
  }
}
</style>
