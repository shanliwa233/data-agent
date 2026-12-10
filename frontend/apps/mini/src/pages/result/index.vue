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
    <view
      v-if="resultState.loading"
      class="iq-card"
    >
      <text class="xs muted">
        正在加载结果…
      </text>
    </view>

    <view
      v-else-if="resultState.error"
      class="iq-card"
    >
      <view class="row">
        <text class="tag r">
          已过期
        </text>
        <view class="spacer" />
      </view>
      <text class="err__title">
        结果已过期
      </text>
      <text class="xs muted err__text">
        {{ resultState.error }}
      </text>
      <view
        class="iq-primary err__cta"
        @tap="askAgain"
      >
        重新提问
      </view>
    </view>

    <template v-else-if="card">
      <ResultCard :card="card" />

      <view class="row actions">
        <view
          class="iq-ghost actions__btn"
          @tap="askAgain"
        >
          继续提问
        </view>
        <button
          class="iq-primary actions__btn actions__btn--pri"
          open-type="share"
        >
          分享给同事
        </button>
      </view>

      <text class="footnote">
        结果可分享给同事 · 分享只带 query_id，不带数据与 SQL
      </text>
    </template>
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

.err__title {
  display: block;
  margin-top: 8px;
  font-size: 13px;
  font-weight: 600;
}

.err__text {
  display: block;
  margin-top: 4px;
}

.err__cta {
  width: 132px;
  margin-top: 12px;
}

.actions {
  gap: 8px;
}

.actions__btn {
  flex: 1;
  margin: 0;
}

.actions__btn--pri {
  border: 1px solid #4f46e5;
  background: #4f46e5;
  color: #ffffff;
  font-size: 12px;
  font-weight: 500;
  line-height: 36px;
}

.actions__btn--pri::after {
  border: none;
}

.footnote {
  display: block;
  margin-top: 12px;
  color: #94a3b8;
  font-size: 10px;
  text-align: center;
}
</style>
