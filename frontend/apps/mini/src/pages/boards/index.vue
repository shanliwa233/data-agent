<script setup lang="ts">
import { onShow } from "@dcloudio/uni-app";
import { ref } from "vue";

import { request } from "../../api/http";
import type { DashboardOut, DashboardRunOut, SubscriptionOut } from "../../api/types";
import { ensureSession, restoreSession } from "../../stores/session";

/** 看板页：只读列表 + 重跑 + 订阅。建模、数据源、权限入口一律不上小程序。 */
const boards = ref<DashboardOut[]>([]);
const loading = ref(false);
const error = ref("");
const runningId = ref<number | null>(null);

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

const subscriptions = ref<Record<number, SubscriptionOut[]>>({});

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

onShow(async () => {
  await restoreSession();
  if (!ensureSession()) {
    return;
  }
  await loadBoards();
});
</script>

<template>
  <view class="iq-page">
    <view v-if="loading" class="iq-card"><text class="iq-sub">加载中…</text></view>

    <view v-else-if="error" class="iq-card">
      <text class="iq-sub">{{ error }}</text>
      <view class="iq-ghost retry" @tap="loadBoards">重试</view>
    </view>

    <view v-else-if="!boards.length" class="iq-card">
      <text class="iq-sub">还没有看板。在电脑端把常用问数保存成看板后，这里会出现。</text>
    </view>

    <view v-for="board in boards" :key="board.id" class="iq-card">
      <view class="row-between">
        <text class="board-name">{{ board.name }}</text>
        <text class="iq-sub">{{ board.chart_type }}</text>
      </view>
      <text v-if="board.question" class="iq-sub board-question">{{ board.question }}</text>
      <view class="board-actions">
        <view class="iq-ghost action" @tap="runBoard(board)">
          {{ runningId === board.id ? "重跑中…" : "立即重跑" }}
        </view>
        <view class="iq-ghost action" @tap="subscribe(board)">
          {{ subscribed(board) ? "已订阅" : "订阅推送" }}
        </view>
      </view>
    </view>
  </view>
</template>

<style scoped>
.row-between {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
}

.board-name {
  font-size: 14px;
  font-weight: 600;
}

.board-question {
  display: block;
  margin-top: 6px;
  line-height: 1.5;
}

.board-actions {
  display: flex;
  gap: 8px;
  margin-top: 10px;
}

.action {
  flex: 1;
  font-size: 12px;
  height: 34px;
  line-height: 34px;
}

.retry {
  margin-top: 10px;
  width: 120px;
}
</style>