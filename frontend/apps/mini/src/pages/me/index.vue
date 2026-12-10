<script setup lang="ts">
import { onShow } from "@dcloudio/uni-app";
import { computed, ref } from "vue";

import { isLoggedIn, loginWithPassword, loginWithWechat, logout, restoreSession, session } from "../../stores/session";

/**
 * 我的：登录 / 账号信息 / 退出。
 * 微信登录在认证中心补齐小程序 grant 之前会返回 503，这里如实展示原因，不做假入口。
 */
const username = ref("analyst01");
const password = ref("");
const busy = ref(false);
const notice = ref("");

const logged = computed(() => isLoggedIn());
const initial = computed(() => (session.name || "我").slice(0, 1));

async function doPasswordLogin(): Promise<void> {
  if (!username.value || !password.value) {
    notice.value = "请填写账号与口令";
    return;
  }
  busy.value = true;
  notice.value = "";
  try {
    await loginWithPassword(username.value, password.value);
    uni.showToast({ title: "登录成功", icon: "none" });
  } catch (error) {
    notice.value = error instanceof Error ? error.message : "登录失败";
  } finally {
    busy.value = false;
  }
}

async function doWechatLogin(): Promise<void> {
  busy.value = true;
  notice.value = "";
  try {
    await loginWithWechat();
    uni.showToast({ title: "登录成功", icon: "none" });
  } catch (error) {
    notice.value = error instanceof Error ? error.message : "微信登录失败";
  } finally {
    busy.value = false;
  }
}

async function doLogout(): Promise<void> {
  await logout();
  notice.value = "已退出，令牌已清除";
  uni.reLaunch({ url: "/pages/home/index" });
}

function goBoards(): void {
  uni.switchTab({ url: "/pages/boards/index" });
}

/** 查询历史是有内容的一页（列表 + 回看），不是把人丢回问数页。 */
function goHistory(): void {
  uni.navigateTo({ url: "/pages/history/index" });
}

function notReady(title: string): void {
  uni.showToast({ title, icon: "none" });
}

onShow(async () => {
  await restoreSession();
});
</script>

<template>
  <view class="iq-page">
    <template v-if="logged">
      <view class="iq-card profile">
        <view class="mavatar mavatar--lg">
          {{ initial }}
        </view>
        <view class="profile__text">
          <text class="profile__name">
            {{ session.name }}
          </text>
          <text class="xs muted">
            {{ session.orgPath || "未归属组织" }} · {{ session.sub }}
          </text>
        </view>
        <view class="spacer" />
        <text class="tag g">
          {{ session.channel === "dev" ? "本地账号" : "微信登录" }}
        </text>
      </view>

      <view class="iq-card identity">
        <view class="row">
          <text class="b sm">
            身份由统一认证中心托管
          </text>
          <view class="spacer" />
          <text class="tag v">
            UniAuth
          </text>
        </view>
        <text class="xs identity__text">
          数据范围：{{ session.orgPath || "按组织下发" }}（行级）<br>
          无权限列不进入模型上下文，越权查询在生成前拦截。
        </text>
        <text
          class="xs identity__link"
          @tap="notReady('授权详情请在电脑端查看')"
        >
          查看我的授权详情 ›
        </text>
      </view>

      <view class="mlist">
        <view
          class="mlist__row"
          @tap="goBoards"
        >
          <text class="mlist__label">
            我的看板
          </text>
          <view class="spacer" />
          <text class="chev">
            ›
          </text>
        </view>
        <view
          class="mlist__row"
          @tap="goHistory"
        >
          <text class="mlist__label">
            查询历史
          </text>
          <view class="spacer" />
          <text class="chev">
            ›
          </text>
        </view>
        <view
          class="mlist__row"
          @tap="notReady('订阅与推送在「看板」页管理')"
        >
          <text class="mlist__label">
            订阅与推送
          </text>
          <view class="spacer" />
          <text class="xs muted">
            每天 08:00
          </text>
        </view>
        <view
          class="mlist__row"
          @tap="notReady('安全设置在电脑端管理')"
        >
          <text class="mlist__label">
            安全设置
          </text>
          <view class="spacer" />
          <text class="xs muted">
            由认证中心托管
          </text>
        </view>
        <view
          class="mlist__row mlist__row--danger"
          @tap="doLogout"
        >
          <text class="mlist__label">
            退出登录
          </text>
          <view class="spacer" />
          <text class="chev">
            ›
          </text>
        </view>
      </view>

      <text class="footnote">
        InsightQL 小程序 v1.0 · 数据仅供内部使用
      </text>
    </template>

    <template v-else>
      <view class="iq-card login-hero">
        <text class="iq-title">
          登录
        </text>
        <text class="xs muted login-hero__text">
          小程序只做问数、结果、看板与订阅；建模与权限管理在电脑端。
        </text>
        <view
          class="iq-primary login-hero__cta"
          :class="{ off: busy }"
          @tap="doWechatLogin"
        >
          微信一键登录
        </view>
      </view>

      <view class="iq-card">
        <view class="row">
          <text class="b sm">
            账号登录
          </text>
          <view class="spacer" />
          <text class="tag n">
            本地 / 体验版
          </text>
        </view>
        <input
          v-model="username"
          class="input"
          placeholder="账号"
        >
        <input
          v-model="password"
          class="input"
          password
          placeholder="口令"
        >
        <view
          class="iq-ghost submit"
          :class="{ off: busy }"
          @tap="doPasswordLogin"
        >
          {{ busy ? "登录中…" : "登录" }}
        </view>
      </view>

      <text class="footnote">
        正式版关闭口令通道，仅保留微信授权
      </text>
    </template>

    <view
      v-if="notice"
      class="iq-card notice"
    >
      <text class="xs muted">
        {{ notice }}
      </text>
    </view>
  </view>
</template>

<style scoped>
.row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.spacer {
  flex: 1;
}

.profile {
  display: flex;
  align-items: center;
  gap: 10px;
}

.mavatar--lg {
  width: 40px;
  height: 40px;
  border-radius: 12px;
  font-size: 14px;
}

.profile__text {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.profile__name {
  font-size: 14px;
  font-weight: 600;
}

.identity {
  border-color: #e0e7ff;
  background: linear-gradient(120deg, #eef2ff, #f0f9ff);
}

.identity__text {
  display: block;
  margin-top: 5px;
  color: #64748b;
  line-height: 1.75;
}

.identity__link {
  display: block;
  margin-top: 6px;
  color: #4338ca;
}

.mlist {
  overflow: hidden;
  border: 1px solid #eef1f6;
  border-radius: 12px;
  background: #ffffff;
}

.mlist__row {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 11px 12px;
  border-bottom: 1px solid #f4f6f9;
}

.mlist__row:last-child {
  border-bottom: none;
}

.mlist__label {
  color: #1e293b;
  font-size: 12px;
}

.mlist__row--danger .mlist__label {
  color: #b91c1c;
}

.chev {
  color: #cbd5e1;
  font-size: 15px;
}

.login-hero__text {
  display: block;
  margin-top: 5px;
  line-height: 1.7;
}

.login-hero__cta {
  margin-top: 12px;
}

.input {
  height: 36px;
  margin-top: 9px;
  padding: 0 10px;
  border: 1px solid #e6e9ef;
  border-radius: 8px;
  background: #ffffff;
  font-size: 12px;
}

.submit {
  margin-top: 10px;
}

.off {
  opacity: 0.5;
}

.notice {
  padding: 10px 12px;
}

.footnote {
  display: block;
  margin-top: 14px;
  color: #94a3b8;
  font-size: 10px;
  text-align: center;
}
</style>
