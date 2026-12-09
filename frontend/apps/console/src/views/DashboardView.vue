<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted } from "vue";

import { statsOverview } from "@insightql/api";
import { useSessionStore } from "@insightql/auth";
import { QEmptyState, QErrorState, QStatusTag } from "@insightql/ui";

import { useQuery } from "../composables/useQuery";
import {
  formatCount,
  formatDateTime,
  formatDuration,
  formatPercent,
  formatRelative,
  statusLabel,
} from "../utils/format";

const session = useSessionStore();
const overview = useQuery(statsOverview);

let timer: number | undefined;

onMounted(async () => {
  await overview.refresh();
  // 权限点 60s 主动重拉，计数同步刷新，避免「权限已收回还看着旧入口」
  timer = window.setInterval(() => {
    void session.ensurePermissionsFresh().then(() => overview.refresh());
  }, 60_000);
});

onBeforeUnmount(() => {
  if (timer !== undefined) {
    window.clearInterval(timer);
  }
});

const deniedPermissions = computed(() =>
  session.permissionChecks.filter((item) => !item.allowed),
);

const failureTone = computed<"warning" | "neutral">(() => {
  const value = overview.data.value;
  if (value === null) {
    return "neutral";
  }
  return value.failed + value.denied > 0 ? "warning" : "neutral";
});
</script>

<template>
  <section class="stack">
    <QErrorState
      v-if="overview.error.value"
      title="工作台数据加载失败"
      :message="overview.error.value"
      @retry="overview.refresh"
    />

    <template v-else>
      <div class="kpis">
        <article class="kpi">
          <p class="kpi__label">
            今日提问
          </p>
          <p class="kpi__value">
            {{
              overview.loading.value && !overview.data.value
                ? "…"
                : formatCount(overview.data.value?.total_queries)
            }}
          </p>
          <p class="kpi__hint">
            只统计你自己的提问（Asia/Shanghai 当日）
          </p>
        </article>

        <article class="kpi">
          <p class="kpi__label">
            成功率
          </p>
          <p class="kpi__value">
            {{ formatPercent(overview.data.value?.success_rate) }}
          </p>
          <p class="kpi__hint">
            成功 {{ overview.data.value?.succeeded ?? 0 }} · 失败 {{ overview.data.value?.failed ?? 0 }} ·
            拒绝 {{ overview.data.value?.denied ?? 0 }}
          </p>
        </article>

        <article class="kpi">
          <p class="kpi__label">
            平均 / P95 耗时
          </p>
          <p class="kpi__value">
            {{ formatDuration(overview.data.value?.avg_duration_ms) }}
            <span class="kpi__sub">/ {{ formatDuration(overview.data.value?.p95_duration_ms) }}</span>
          </p>
          <p class="kpi__hint">
            只按成功查询计算，失败不计入耗时
          </p>
        </article>

        <article class="kpi">
          <p class="kpi__label">
            数据资产
          </p>
          <p class="kpi__value">
            {{ formatCount(overview.data.value?.table_count) }}
            <span class="kpi__sub">张表</span>
          </p>
          <p class="kpi__hint">
            {{ overview.data.value?.datasource_count ?? 0 }} 个数据源，来自最近一次 Schema 同步
          </p>
        </article>
      </div>

      <section class="card">
        <header class="card__head">
          <h2>最近失败</h2>
          <QStatusTag
            :tone="failureTone"
            :label="`${(overview.data.value?.failed ?? 0) + (overview.data.value?.denied ?? 0)} 条待归因`"
          />
        </header>
        <QEmptyState
          v-if="!(overview.data.value?.recent_failures ?? []).length"
          title="今天没有失败查询"
          description="失败的提问会出现在这里，并带错误码用于 Badcase 归因。"
        />
        <ul
          v-else
          class="failures"
        >
          <li
            v-for="item in overview.data.value?.recent_failures ?? []"
            :key="item.id"
            class="failures__item"
          >
            <div class="failures__main">
              <p class="failures__question">
                {{ item.question }}
              </p>
              <p class="failures__meta">
                {{ formatDateTime(item.created_at) }} · 耗时 {{ formatDuration(item.duration_ms) }}
              </p>
            </div>
            <div class="failures__tags">
              <QStatusTag
                tone="warning"
                :label="statusLabel(item.status)"
              />
              <code class="failures__code">{{ item.error_code || "—" }}</code>
            </div>
          </li>
        </ul>
      </section>

      <section class="card">
        <header class="card__head">
          <h2>数据源健康</h2>
          <RouterLink
            v-if="session.hasPermission('text2sql:datasource:manage')"
            class="card__link"
            to="/datasources"
          >
            管理数据源
          </RouterLink>
        </header>
        <QEmptyState
          v-if="!(overview.data.value?.datasources ?? []).length"
          title="还没有接入数据源"
          description="接入后这里会显示同步时间与表规模。"
        />
        <ul
          v-else
          class="health"
        >
          <li
            v-for="item in overview.data.value?.datasources ?? []"
            :key="item.code"
            class="health__item"
          >
            <div>
              <p class="health__name">
                {{ item.name }}
                <code class="health__code">{{ item.code }}</code>
              </p>
              <p class="health__meta">
                {{ item.table_count }} 张表 · {{ item.column_count }} 个字段 ·
                同步于 {{ formatRelative(item.last_sync_at) }}
              </p>
            </div>
            <QStatusTag
              :tone="item.status === 1 ? 'success' : 'neutral'"
              :label="item.status === 1 ? '启用' : '停用'"
              dot
            />
          </li>
        </ul>
      </section>

      <section class="card">
        <header class="card__head">
          <h2>我的权限</h2>
          <span class="card__meta">
            policy {{ session.policyHash || "—" }}
          </span>
        </header>
        <p class="hint">
          权限点由认证中心 <code>batch-check</code> 实时判定；前端只展示入口，不判断数据范围。
        </p>
        <ul class="chips">
          <li
            v-for="item in session.permissionChecks"
            :key="item.code"
          >
            <QStatusTag
              :tone="item.allowed ? 'success' : 'neutral'"
              :label="item.code"
              :dot="item.allowed"
            />
          </li>
        </ul>
        <p
          v-if="deniedPermissions.length"
          class="hint"
        >
          未授予 {{ deniedPermissions.length }} 个权限点，需要时请联系管理员在 UniAuth 授权。
        </p>
      </section>
    </template>
  </section>
</template>

<style scoped>
.stack {
  display: flex;
  flex-direction: column;
  gap: var(--iq-space-4);
}

.kpis {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--iq-space-4);
}

.kpi {
  padding: var(--iq-space-4);
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
  box-shadow: var(--iq-shadow-sm);
}

.kpi__label {
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
  letter-spacing: 0.04em;
  text-transform: uppercase;
}

.kpi__value {
  margin: var(--iq-space-2) 0 var(--iq-space-1);
  font-size: var(--iq-font-size-2xl);
  font-weight: 650;
  letter-spacing: -0.01em;
}

.kpi__sub {
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-md);
  font-weight: 500;
}

.kpi__hint {
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
  line-height: 1.5;
}

.card {
  padding: var(--iq-space-4) var(--iq-space-5) var(--iq-space-5);
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
  box-shadow: var(--iq-shadow-sm);
}

.card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--iq-space-3);
  margin-bottom: var(--iq-space-3);
}

.card__head h2 {
  margin: 0;
  font-size: var(--iq-font-size-md);
  font-weight: 600;
}

.card__link {
  color: var(--iq-color-primary);
  font-size: var(--iq-font-size-sm);
  text-decoration: none;
}

.card__meta {
  color: var(--iq-color-text-muted);
  font-family: var(--iq-font-mono);
  font-size: 11px;
}

.failures,
.health {
  margin: 0;
  padding: 0;
  list-style: none;
}

.failures__item,
.health__item {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--iq-space-4);
  padding: var(--iq-space-3) 0;
  border-bottom: 1px solid var(--iq-color-border);
}

.failures__item:last-child,
.health__item:last-child {
  border-bottom: 0;
  padding-bottom: 0;
}

.failures__question,
.health__name {
  margin: 0;
  font-size: var(--iq-font-size-sm);
}

.failures__meta,
.health__meta {
  margin: 4px 0 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.failures__tags {
  display: flex;
  align-items: center;
  gap: var(--iq-space-2);
}

.failures__code,
.health__code {
  padding: 2px 6px;
  border-radius: var(--iq-radius-sm);
  background: var(--iq-color-neutral-soft);
  color: var(--iq-color-neutral);
  font-family: var(--iq-font-mono);
  font-size: 11px;
}

.chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--iq-space-2);
  margin: var(--iq-space-3) 0 0;
  padding: 0;
  list-style: none;
}

.hint {
  margin: var(--iq-space-2) 0 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  line-height: 1.6;
}

@media (max-width: 1100px) {
  .kpis {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 640px) {
  .kpis {
    grid-template-columns: 1fr;
  }
}
</style>