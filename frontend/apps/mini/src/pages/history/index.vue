<script setup lang="ts">
import { onPullDownRefresh, onReachBottom, onShow } from "@dcloudio/uni-app";
import { computed, ref } from "vue";

import { pageQueries } from "../../api/ask";
import type { QueryLogListOut } from "../../api/types";
import { ensureSession, restoreSession, session } from "../../stores/session";
import { hasSnapshot, statusClass, statusLabel } from "../../utils/status";

/**
 * 查询历史：一条一条列自己的问数，点进去回看当时的快照。
 *
 * 这里不做「把问题填回输入框」——那是重跑，得由用户在结果页明确点。
 * 分页用主键游标（before_id），不用页码：翻页时新记录插进来不会重复或漏项。
 */
type HistoryItem = QueryLogListOut["items"][number];

const PAGE_SIZE = 20;

const items = ref<HistoryItem[]>([]);
const loading = ref(false);
const loaded = ref(false);
const finished = ref(false);
const error = ref("");

const logged = computed(() => Boolean(session.sub));

function formatTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const pad = (n: number): string => String(n).padStart(2, "0");
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(
    date.getMinutes(),
  )}`;
}

async function loadPage(reset = false): Promise<void> {
  if (loading.value) {
    return;
  }
  if (!reset && finished.value) {
    return;
  }
  loading.value = true;
  error.value = "";
  try {
    const beforeId = reset ? undefined : items.value[items.value.length - 1]?.query_id;
    const body = await pageQueries(PAGE_SIZE, beforeId);
    items.value = reset ? body.items : [...items.value, ...body.items];
    finished.value = body.items.length < PAGE_SIZE;
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "历史加载失败";
  } finally {
    loading.value = false;
    loaded.value = true;
  }
}

function open(item: HistoryItem): void {
  const publicRef = item.public_id ?? String(item.query_id);
  const params = [
    `queryId=${encodeURIComponent(publicRef)}`,
    "from=history",
    `status=${encodeURIComponent(item.status)}`,
    `question=${encodeURIComponent(item.question)}`,
  ];
  uni.navigateTo({ url: `/pages/result/index?${params.join("&")}` });
}

function goLogin(): void {
  uni.switchTab({ url: "/pages/me/index" });
}

function goAsk(): void {
  uni.switchTab({ url: "/pages/chat/index" });
}

onShow(async () => {
  await restoreSession();
  if (!ensureSession()) {
    loaded.value = true;
    return;
  }
  await loadPage(true);
});

onPullDownRefresh(async () => {
  try {
    await loadPage(true);
  } finally {
    uni.stopPullDownRefresh();
  }
});

onReachBottom(() => {
  void loadPage();
});
</script>

<template>
  <view class="iq-page">
    <text class="xs muted hint">
      只列你自己的问数；点一条回看当时的结果快照，不会替你重新跑。
    </text>

    <view
      v-if="!logged"
      class="iq-card empty"
    >
      <text class="xs muted">
        登录后可以看到自己的问数记录
      </text>
      <view
        class="iq-primary empty__cta"
        @tap="goLogin"
      >
        去登录
      </view>
    </view>

    <view
      v-else-if="!loaded && loading"
      class="iq-card"
    >
      <text class="xs muted">
        加载中…
      </text>
    </view>

    <view
      v-else-if="error && !items.length"
      class="iq-card empty"
    >
      <text class="xs muted">
        {{ error }}
      </text>
      <view
        class="iq-ghost empty__cta"
        @tap="loadPage(true)"
      >
        重试
      </view>
    </view>

    <view
      v-else-if="loaded && !items.length"
      class="iq-card empty"
    >
      <text class="xs muted">
        还没有问过数，先问一句试试
      </text>
      <view
        class="iq-ghost empty__cta"
        @tap="goAsk"
      >
        提一个问题
      </view>
    </view>

    <template v-else>
      <view class="mlist">
        <view
          v-for="item in items"
          :key="item.query_id"
          class="mlist__row"
          @tap="open(item)"
        >
          <view class="mlist__main">
            <text class="mlist__q">
              {{ item.question }}
            </text>
            <view class="mlist__meta">
              <text
                class="tag"
                :class="statusClass(item.status)"
              >
                {{ statusLabel(item.status) }}
              </text>
              <text
                v-if="hasSnapshot(item.status)"
                class="xs muted"
              >
                {{ item.row_count ?? 0 }} 行
              </text>
              <text
                v-else
                class="xs muted"
              >
                {{ item.error_code || "无结果" }}
              </text>
              <text
                v-if="item.elapsed_ms"
                class="xs muted"
              >
                {{ (item.elapsed_ms / 1000).toFixed(1) }}s
              </text>
              <view class="spacer" />
              <text class="xs muted">
                {{ formatTime(item.created_at) }}
              </text>
            </view>
          </view>
          <text class="chev">
            ›
          </text>
        </view>
      </view>

      <text class="xs muted foot">
        {{ loading ? "加载中…" : finished ? "没有更多了" : "上滑加载更多" }}
      </text>
    </template>
  </view>
</template>

<style scoped>
.hint {
  display: block;
  margin: 0 2px 10px;
  line-height: 1.6;
}

.spacer {
  flex: 1;
}

.empty {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 10px;
  padding: 14px 12px;
}

.empty__cta {
  width: 120px;
  margin: 0;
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
  gap: 8px;
  padding: 11px 12px;
  border-bottom: 1px solid #f4f6f9;
}

.mlist__row:last-child {
  border-bottom: none;
}

.mlist__main {
  flex: 1;
  min-width: 0;
}

.mlist__q {
  display: block;
  overflow: hidden;
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mlist__meta {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-top: 4px;
}

.chev {
  color: #cbd5e1;
  font-size: 15px;
}

.foot {
  display: block;
  margin-top: 10px;
  text-align: center;
}
</style>