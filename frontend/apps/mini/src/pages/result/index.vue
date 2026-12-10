<script setup lang="ts">
import { onLoad, onShareAppMessage } from "@dcloudio/uni-app";
import { computed, ref } from "vue";

import ResultCard from "../../components/ResultCard.vue";
import { ensureSession, restoreSession } from "../../stores/session";
import { ensureCard, resultState } from "../../stores/result";

/** 结果页：内存里有卡片就直接渲染；从分享进来则按 query_id 拉快照。 */
const queryId = ref("");

onLoad(async (options) => {
  queryId.value = String((options as Record<string, string> | undefined)?.queryId ?? "");
  await restoreSession();
  if (!ensureSession()) {
    return;
  }
  if (queryId.value) {
    await ensureCard(queryId.value);
  }
});

const card = computed(() => resultState.card);

onShareAppMessage(() => ({
  title: card.value ? `InsightQL：${card.value.question}` : "InsightQL 问数",
  // 只带 query_id：不带 SQL、不带数据单元格（frontend/AGENTS.md §9）
  path: `/pages/result/index?queryId=${queryId.value}`,
}));

function askAgain(): void {
  uni.switchTab({ url: "/pages/chat/index" });
}
</script>

<template>
  <view class="iq-page">
    <view v-if="resultState.loading" class="iq-card">
      <text class="iq-sub">正在加载结果…</text>
    </view>

    <view v-else-if="resultState.error" class="iq-card">
      <text class="iq-title">结果已过期</text>
      <text class="iq-sub block">{{ resultState.error }}</text>
      <view class="iq-primary retry" @tap="askAgain">重新提问</view>
    </view>

    <template v-else-if="card">
      <ResultCard :card="card" />
      <view class="iq-ghost bottom" @tap="askAgain">继续提问</view>
    </template>
  </view>
</template>

<style scoped>
.block {
  display: block;
  margin: 8px 0 12px;
  line-height: 1.6;
}

.retry {
  width: 140px;
}

.bottom {
  margin-top: 4px;
}
</style>