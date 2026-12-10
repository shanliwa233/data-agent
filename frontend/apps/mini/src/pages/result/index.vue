<script setup lang="ts">
import { onLoad, onShareAppMessage } from "@dcloudio/uni-app";
import { computed, ref } from "vue";

import ResultCard from "../../components/ResultCard.vue";
import { ensureSession, restoreSession } from "../../stores/session";
import { ensureCard, resultState, setUnavailable } from "../../stores/result";
import { hasSnapshot, missingSnapshotText } from "../../utils/status";

/**
 * 结果页：内存里有卡片就直接渲染；从历史或分享进来则按 query_id 拉快照。
 *
 * 历史里点进来的有两种：成功过的（有快照，按当时的形态回放）和没成功的
 * （没有快照，直接说明失败原因，不假装「结果已过期」）。
 */
const queryId = ref("");
const fromHistory = ref(false);
const status = ref("");
const askedQuestion = ref("");

onLoad(async (options) => {
  const params = (options ?? {}) as Record<string, string>;
  queryId.value = String(params.queryId ?? "");
  fromHistory.value = params.from === "history";
  status.value = String(params.status ?? "");
  askedQuestion.value = String(params.question ?? "");
  await restoreSession();
  if (!ensureSession() || !queryId.value) {
    return;
  }
  if (status.value && !hasSnapshot(status.value)) {
    // 失败/取消/超时本来就没有快照，别去拉必然 404 的卡片接口。
    setUnavailable(queryId.value, missingSnapshotText(status.value));
    return;
  }
  await ensureCard(queryId.value);
});

const card = computed(() => resultState.card);
const failed = computed(() => !resultState.loading && !card.value && Boolean(resultState.error));
const canRerun = computed(() => Boolean(askedQuestion.value || card.value?.question));

onShareAppMessage(() => ({
  title: card.value ? `InsightQL：${card.value.question}` : "InsightQL 问数",
  // 只带 query_id：不带 SQL、不带数据单元格（frontend/AGENTS.md §9）
  path: `/pages/result/index?queryId=${queryId.value}`,
}));

/** 继续提问：把原问题带回输入框，追问时不用重新敲一遍。 */
function continueAsk(): void {
  const text = card.value?.question ?? askedQuestion.value;
  if (text) {
    uni.setStorageSync("iq.pendingQuestion", text);
  }
  uni.switchTab({ url: "/pages/chat/index" });
}

/** 重跑：用户明确点了才重跑，回问数页带上原问题并直接发出（不静默重跑）。 */
function rerun(): void {
  const text = askedQuestion.value || card.value?.question || "";
  if (text) {
    uni.setStorageSync("iq.pendingQuestion", text);
    uni.setStorageSync("iq.autoAsk", "1");
  }
  uni.switchTab({ url: "/pages/chat/index" });
}
</script>

<template>
  <view class="iq-page">
    <view
      v-if="!queryId"
      class="iq-card"
    >
      <text class="xs muted">
        没有指定要回看哪一次问数，回首页或历史里点一条试试。
      </text>
    </view>

    <view
      v-else-if="resultState.loading"
      class="iq-card"
    >
      <text class="xs muted">
        正在加载结果…
      </text>
    </view>

    <view
      v-else-if="failed"
      class="iq-card"
    >
      <view class="row">
        <text
          class="tag"
          :class="status === 'success' ? 'y' : 'r'"
        >
          {{ status === "success" ? "快照缺失" : "没有结果" }}
        </text>
        <view class="spacer" />
      </view>
      <text class="err__q">
        {{ askedQuestion || "这次问数" }}
      </text>
      <text class="err__title">
        {{ resultState.error }}
      </text>
      <text
        v-if="askedQuestion"
        class="xs muted err__text"
      >
        快照只保留一段时间，过期后只剩问句本身；要同样的数据请按原问题重跑。
      </text>
      <view
        v-if="canRerun"
        class="iq-primary err__cta"
        @tap="rerun"
      >
        按原问题重跑
      </view>
      <view
        v-else
        class="iq-primary err__cta"
        @tap="continueAsk"
      >
        去问一句
      </view>
    </view>

    <template v-else-if="card">
      <view
        v-if="fromHistory"
        class="iq-card replaybar"
      >
        <text class="tag n">
          历史回放
        </text>
        <text class="xs replaybar__text">
          结果来自 <b>{{ card.created_at || "当时" }}</b> 的快照（结论 + 图表 + 前 20
          行），不是当前实时数据；要全量请重跑。
        </text>
      </view>

      <ResultCard :card="card" />

      <view class="row actions">
        <view
          class="iq-ghost actions__btn"
          @tap="continueAsk"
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

.replaybar {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  border-color: #e0e7ff;
  background: #eef2ff;
}

.replaybar__text {
  flex: 1;
  color: #475569;
  line-height: 1.6;
}

.err__q {
  display: block;
  margin-top: 10px;
  color: #0f172a;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.55;
}

.err__title {
  display: block;
  margin-top: 8px;
  font-size: 12px;
  line-height: 1.6;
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