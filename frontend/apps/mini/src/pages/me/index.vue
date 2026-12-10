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

onShow(async () => {
  await restoreSession();
});
</script>

<template>
  <view class="iq-page">
    <view v-if="logged" class="iq-card">
      <text class="iq-title">{{ session.name }}</text>
      <text class="iq-sub block">{{ session.orgPath || "未归属组织" }} · {{ session.sub }}</text>
      <text class="iq-sub block">登录渠道：{{ session.channel === "dev" ? "账号口令（本地）" : "微信" }}</text>
      <view class="iq-ghost logout" @tap="doLogout">退出登录</view>
    </view>

    <template v-else>
      <view class="iq-card">
        <text class="iq-title">登录</text>
        <text class="iq-sub block">小程序只做问数、结果、看板与订阅；建模与权限管理在电脑端。</text>
        <view class="iq-primary wx" @tap="doWechatLogin">微信一键登录</view>
      </view>

      <view class="iq-card">
        <text class="section-title">账号登录（本地 / 体验版）</text>
        <input v-model="username" class="input" placeholder="账号" />
        <input v-model="password" class="input" password placeholder="口令" />
        <view class="iq-ghost submit" :class="{ disabled: busy }" @tap="doPasswordLogin">
          {{ busy ? "登录中…" : "登录" }}
        </view>
      </view>
    </template>

    <view v-if="notice" class="iq-card">
      <text class="iq-sub">{{ notice }}</text>
    </view>
  </view>
</template>

<style scoped>
.block {
  display: block;
  margin-top: 6px;
  line-height: 1.6;
}

.wx {
  margin-top: 14px;
}

.section-title {
  font-size: 14px;
  font-weight: 600;
}

.input {
  margin-top: 10px;
  border: 1px solid #e6e9ef;
  border-radius: 7px;
  padding: 10px;
  font-size: 14px;
}

.submit {
  margin-top: 12px;
}

.logout {
  margin-top: 16px;
}

.disabled {
  opacity: 0.5;
}
</style>