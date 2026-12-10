<script setup lang="ts">
import { onShow } from "@dcloudio/uni-app";
import { ref } from "vue";

import { recentQueries } from "../../api/ask";
import type { QueryLogListOut } from "../../api/types";
import { ensureSession, restoreSession, session } from "../../stores/session";

/** 首页只做「一句话入口 + 最近三条」：小程序不承载建模、权限等后台能力。 */
const recent = ref<QueryLogListOut["items"]>([]);
const loaded = ref(false);

onShow(async () => {
  await restoreSession();
  if (!ensureSession()) {
    loaded.value = true;
    return;
  }
  try {
    const body = await recentQueries(3);
    recent.value = body.items;
  } catch {
    recent.value = [];
  } finally {
    loaded.value = true;
  }
});

function goAsk(): void {
  uni.switchTab({ url: "/pages/chat/index" });
}

function goLogin(): void {
  uni.switchTab({ url: "/pages/me/index" });
}
</script>

<template>
  <view class="iq-page">
    <view class="iq-card hero">
      <text class="iq-title">一句话问数</text>
      <text class="iq-sub hero-sub">用日常说法问业务数据，结果会给你结论、一张图和明细。</text>
      <view class="iq-primary hero-cta" @tap="goAsk">现在提问</view>
    </view>

    <view class="iq-card">
      <view class="row-between">
        <text class="section-title">最近问数</text>
        <text class="iq-sub">{{ session.name || "未登录" }}</text>
      </view>

      <view v-if="!loaded" class="iq-sub">加载中…</view>

      <view v-else-if="!session.sub" class="empty">
        <text class="iq-sub">登录后可以看到自己的问数记录</text>
        <view class="iq-ghost empty-cta" @tap="goLogin">去登录</view>
      </view>

      <view v-else-if="!recent.length" class="empty">
        <text class="iq-sub">还没有问过数，先问一句试试</text>
      </view>

      <view v-for="item in recent" :key="item.query_id" class="recent-item" @tap="goAsk">
        <text class="recent-question">{{ item.question }}</text>
        <text class="iq-sub">{{ item.status }} · {{ item.row_count ?? 0 }} 行</text>
      </view>
    </view>
  </view>
</template>

<style scoped>
.hero {
  padding: 18px 14px;
}

.hero-sub {
  display: block;
  margin-top: 6px;
  line-height: 1.6;
}

.hero-cta {
  margin-top: 14px;
}

.row-between {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
}

.section-title {
  font-size: 14px;
  font-weight: 600;
}

.empty {
  padding: 16px 0 4px;
}

.empty-cta {
  margin-top: 10px;
}

.recent-item {
  padding: 10px 0;
  border-bottom: 1px solid #f1f5f9;
}

.recent-question {
  display: block;
  font-size: 13px;
  margin-bottom: 4px;
}
</style>