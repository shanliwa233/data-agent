<script setup lang="ts">
import { onPullDownRefresh, onShow } from "@dcloudio/uni-app";
import { computed, ref } from "vue";

import { recentQueries } from "../../api/ask";
import type { QueryLogListOut } from "../../api/types";
import { ensureSession, restoreSession, session } from "../../stores/session";
import { statusClass, statusLabel } from "../../utils/status";

/** 首页只做「一句话入口 + 最近三条」：小程序不承载建模、权限等后台能力。 */
const PREVIEW = 3;
const FETCH = 20;

const recent = ref<QueryLogListOut["items"]>([]);
const loaded = ref(false);

const SAMPLES = ["上月华东区品类同比", "退款率 Top10 渠道", "昨天的支付订单量"];

const greeting = computed(() => {
  const hour = new Date().getHours();
  if (hour < 6) {
    return "夜里好";
  }
  if (hour < 12) {
    return "上午好";
  }
  if (hour < 18) {
    return "下午好";
  }
  return "晚上好";
});

const initial = computed(() => (session.name || "我").slice(0, 1));

/** 首页只露三条，全量在「查询历史」里；概览的条数按拉到的上限加个 +。 */
const preview = computed(() => recent.value.slice(0, PREVIEW));
const recentCount = computed(() =>
  recent.value.length >= FETCH ? `${FETCH}+` : String(recent.value.length),
);

const latest = computed(() => recent.value[0] ?? null);

const latestStatus = computed(() => (latest.value ? statusLabel(latest.value.status) : "—"));

async function load(): Promise<void> {
  await restoreSession();
  if (!ensureSession()) {
    loaded.value = true;
    return;
  }
  try {
    const body = await recentQueries(FETCH);
    recent.value = body.items;
  } catch {
    recent.value = [];
  } finally {
    loaded.value = true;
  }
}

onShow(load);

onPullDownRefresh(async () => {
  try {
    await load();
  } finally {
    uni.stopPullDownRefresh();
  }
});

/** 推荐问题：只把问句带到输入框，用户自己确认后发送。 */
function askWith(text: string): void {
  uni.setStorageSync("iq.pendingQuestion", text);
  uni.removeStorageSync("iq.autoAsk");
  uni.switchTab({ url: "/pages/chat/index" });
}

/** 最近问数：点一条是「回看当时的结果」，不是把问题填回输入框。 */
function openHistory(item: QueryLogListOut["items"][number]): void {
  const publicRef = item.public_id ?? String(item.query_id);
  const params = [
    `queryId=${encodeURIComponent(publicRef)}`,
    "from=history",
    `status=${encodeURIComponent(item.status)}`,
    `question=${encodeURIComponent(item.question)}`,
  ];
  uni.navigateTo({ url: `/pages/result/index?${params.join("&")}` });
}

function goHistory(): void {
  uni.navigateTo({ url: "/pages/history/index" });
}

function goAsk(): void {
  uni.switchTab({ url: "/pages/chat/index" });
}

function goLogin(): void {
  uni.switchTab({ url: "/pages/me/index" });
}
</script>

<template>
  <view class="iq-page">
    <view class="greet">
      <view class="mavatar">
        {{ initial }}
      </view>
      <view class="greet__text">
        <text class="greet__hi">
          {{ greeting }}，{{ session.name || "朋友" }}
        </text>
        <text class="xs muted">
          {{ session.orgPath || "未归属组织 · 登录后可见自己的问数" }}
        </text>
      </view>
      <view class="spacer" />
      <text
        class="tag"
        :class="session.sub ? 'g' : 'n'"
      >
        {{ session.sub ? "已登录" : "未登录" }}
      </text>
    </view>

    <view
      class="search"
      @tap="goAsk"
    >
      <text class="search__dot" />
      <text class="search__hint">
        问点什么…例如“上月华东区各品类销售额同比”
      </text>
    </view>

    <text class="mtitle">
      推荐问题
    </text>
    <view class="pills">
      <text
        v-for="item in SAMPLES"
        :key="item"
        class="pill"
        @tap="askWith(item)"
      >
        {{ item }}
      </text>
    </view>

    <text class="mtitle">
      今日概览
    </text>
    <view class="mkt">
      <view class="mkt__cell">
        <text class="xs muted">
          最近问数
        </text>
        <view class="mkt__val">
          <b>{{ recentCount }}</b><text class="xs muted">
            条
          </text>
        </view>
      </view>
      <view class="mkt__cell">
        <text class="xs muted">
          最近一次
        </text>
        <view class="mkt__val">
          <b>{{ latestStatus }}</b>
          <text class="xs muted">
            {{ latest?.row_count ?? 0 }} 行
          </text>
        </view>
      </view>
    </view>

    <view class="mtitle-row">
      <text class="mtitle">
        最近问数
      </text>
      <view class="spacer" />
      <text
        class="xs more"
        @tap="goHistory"
      >
        查询历史 ›
      </text>
    </view>

    <view
      v-if="!loaded"
      class="iq-card"
    >
      <text class="xs muted">
        加载中…
      </text>
    </view>

    <view
      v-else-if="!session.sub"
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
      v-else-if="!recent.length"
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

    <view
      v-else
      class="iq-card mlist"
    >
      <view
        v-for="item in preview"
        :key="item.query_id"
        class="mlist__row"
        @tap="openHistory(item)"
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
            <text class="xs muted">
              {{ item.row_count ?? 0 }} 行
            </text>
            <text
              v-if="item.elapsed_ms"
              class="xs muted"
            >
              {{ (item.elapsed_ms / 1000).toFixed(1) }}s
            </text>
          </view>
        </view>
        <text class="chev">
          ›
        </text>
      </view>
    </view>

    <text class="footnote">
      数据仅供内部使用 · 权限由统一认证中心实时下发
    </text>
  </view>
</template>

<style scoped>
.greet {
  display: flex;
  align-items: center;
  gap: 9px;
  margin: 2px 2px 12px;
}

.greet__text {
  display: flex;
  flex-direction: column;
}

.greet__hi {
  font-size: 13px;
  font-weight: 600;
}

.search {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid #e6e9ef;
  border-radius: 12px;
  background: #ffffff;
}

.search__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #a5b4fc;
}

.search__hint {
  color: #94a3b8;
  font-size: 11.5px;
}

.pills {
  margin-bottom: 2px;
}

.mkt {
  display: flex;
  gap: 8px;
}

.mkt__cell {
  flex: 1;
  padding: 9px 10px;
  border: 1px solid #eef1f6;
  border-radius: 10px;
  background: #ffffff;
}

.mkt__val {
  display: flex;
  align-items: baseline;
  gap: 5px;
  margin-top: 2px;
}

.mkt b {
  font-size: 15px;
  font-weight: 600;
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
  padding: 0;
  overflow: hidden;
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

.footnote {
  display: block;
  margin-top: 14px;
  color: #94a3b8;
  font-size: 10px;
  text-align: center;
}

.mtitle-row {
  display: flex;
  align-items: center;
}

.more {
  margin-top: 6px;
  color: #4f46e5;
}
</style>
