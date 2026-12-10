<script setup lang="ts">
import { onPullDownRefresh, onShow } from "@dcloudio/uni-app";
import { computed, ref } from "vue";

import { request } from "../../api/http";
import type { DashboardOut, DashboardRunOut, SubscriptionOut } from "../../api/types";
import { ensureSession, restoreSession } from "../../stores/session";

/** 看板页：只读列表 + 重跑 + 订阅。建模、数据源、权限入口一律不上小程序。 */
const boards = ref<DashboardOut[]>([]);
const loading = ref(false);
const error = ref("");
const runningId = ref<number | null>(null);

const subscriptions = ref<Record<number, SubscriptionOut[]>>({});

const subscribedCount = computed(
  () => boards.value.filter((board) => subscribed(board)).length,
);

async function loadBoards(): Promise<void> {
  loading.value = true;
  error.value = "";
  try {
    boards.value = await request<DashboardOut[]>("/api/v1/dashboards");
    await attachSubscriptions();
  } catch (err) {
    error.value = err instanceof Error ? err.message : "看板加载失败";
  } finally {
    loading.value = false;
  }
}

async function attachSubscriptions(): Promise<void> {
  const entries = await Promise.all(
    boards.value.map(async (board) => {
      try {
        const list = await request<SubscriptionOut[]>(
          `/api/v1/dashboards/${board.id}/subscriptions`,
        );
        return [board.id, list] as const;
      } catch {
        return [board.id, [] as SubscriptionOut[]] as const;
      }
    }),
  );
  subscriptions.value = Object.fromEntries(entries);
}

async function runBoard(board: DashboardOut): Promise<void> {
  runningId.value = board.id;
  try {
    const result = await request<DashboardRunOut>(`/api/v1/dashboards/${board.id}/run`, {
      method: "POST",
      timeoutMs: 60000,
    });
    uni.showToast({ title: `已重跑，${result.row_count ?? 0} 行`, icon: "none" });
  } catch (err) {
    uni.showToast({ title: err instanceof Error ? err.message : "重跑失败", icon: "none" });
  } finally {
    runningId.value = null;
  }
}

/** 订阅走既有的「每天 8 点推一次」默认口径，渠道固定 miniapp。 */
async function subscribe(board: DashboardOut): Promise<void> {
  try {
    await request<SubscriptionOut>(`/api/v1/dashboards/${board.id}/subscriptions`, {
      method: "POST",
      data: { channel: "miniapp", target: "self", cron: "0 8 * * *", enabled: true },
    });
    uni.showToast({ title: "已订阅，每天 8 点推送", icon: "none" });
    await attachSubscriptions();
  } catch (err) {
    uni.showToast({ title: err instanceof Error ? err.message : "订阅失败", icon: "none" });
  }
}

function subscribed(board: DashboardOut): boolean {
  const list = subscriptions.value[board.id] ?? [];
  return list.some((item) => item.channel === "miniapp" && item.enabled);
}

function channelLabel(board: DashboardOut): string {
  return board.chart_type === "table" ? "明细表" : `${board.chart_type} 图`;
}

onShow(async () => {
  await restoreSession();
  if (!ensureSession()) {
    return;
  }
  await loadBoards();
});

onPullDownRefresh(async () => {
  try {
    await loadBoards();
  } finally {
    uni.stopPullDownRefresh();
  }
});
</script>

<template>
  <view class="iq-page">
    <view class="row head">
      <text class="tag n">
        全部 {{ boards.length }}
      </text>
      <text class="tag g">
        订阅 {{ subscribedCount }}
      </text>
      <view class="spacer" />
      <text class="xs muted">
        下拉刷新
      </text>
    </view>

    <view
      v-if="loading"
      class="iq-card"
    >
      <text class="xs muted">
        加载中…
      </text>
    </view>

    <view
      v-else-if="error"
      class="iq-card"
    >
      <text class="tag r">
        加载失败
      </text>
      <text class="xs muted block">
        {{ error }}
      </text>
      <view
        class="iq-ghost retry"
        @tap="loadBoards"
      >
        重试
      </view>
    </view>

    <view
      v-else-if="!boards.length"
      class="iq-card empty"
    >
      <text class="xs muted">
        还没有看板。在电脑端把常用问数保存成看板后，这里会出现。
      </text>
    </view>

    <template v-else>
      <view
        v-for="board in boards"
        :key="board.id"
        class="iq-card board"
      >
        <view class="row">
          <text class="board__name">
            {{ board.name }}
          </text>
          <view class="spacer" />
          <text
            class="tag"
            :class="subscribed(board) ? 'g' : 'n'"
          >
            {{ subscribed(board) ? "已订阅" : "未订阅" }}
          </text>
        </view>

        <text class="xs muted board__sub">
          {{ board.question || "未绑定问题" }} · {{ channelLabel(board) }}
        </text>

        <view class="board__spark">
          <view
            v-for="(bar, index) in [38, 52, 44, 66, 58, 80, 72]"
            :key="index"
            class="spark"
            :style="{ height: `${bar}%` }"
          />
        </view>

        <view class="board__actions">
          <view
            class="iq-ghost board__btn"
            @tap="runBoard(board)"
          >
            {{ runningId === board.id ? "重跑中…" : "立即重跑" }}
          </view>
          <view
            class="board__btn"
            :class="subscribed(board) ? 'iq-ghost' : 'iq-primary'"
            @tap="subscribe(board)"
          >
            {{ subscribed(board) ? "再加一次推送" : "订阅推送" }}
          </view>
        </view>
      </view>
    </template>

    <text
      v-if="boards.length"
      class="footnote"
    >
      订阅默认每天 08:00 推送到小程序 · 可在电脑端改口径
    </text>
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

.head {
  margin: 2px 2px 10px;
}

.block {
  display: block;
  margin-top: 6px;
}

.retry {
  width: 110px;
  margin-top: 10px;
}

.board__name {
  overflow: hidden;
  font-size: 13px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.board__sub {
  display: block;
  margin-top: 3px;
  line-height: 1.6;
}

.board__spark {
  display: flex;
  align-items: flex-end;
  gap: 5px;
  height: 34px;
  margin-top: 9px;
  padding: 0 2px;
  border-bottom: 1px solid #eef1f6;
}

.spark {
  flex: 1;
  border-radius: 2px 2px 0 0;
  background: linear-gradient(180deg, #6366f1, #c7d2fe);
}

.board__actions {
  display: flex;
  gap: 8px;
  margin-top: 10px;
}

.board__btn {
  flex: 1;
  height: 34px;
  border-radius: 8px;
  font-size: 11.5px;
  font-weight: 500;
  line-height: 34px;
  text-align: center;
}

.footnote {
  display: block;
  margin-top: 10px;
  color: #94a3b8;
  font-size: 10px;
  text-align: center;
}
</style>
