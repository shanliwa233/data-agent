<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";

import {
  ApiError,
  createSemanticDraft,
  deleteSemanticDraft,
  getSemanticModel,
  listSemanticDatasources,
  listSemanticModels,
  publishSemanticModel,
  rollbackSemanticModel,
  updateSemanticDraft,
} from "@insightql/api";
import type {
  MdlDiff,
  MdlDiffEntry,
  MdlDocument,
  ModelVersion,
  ModelVersionDetail,
  SemanticDatasource,
} from "@insightql/api";
import { PERMISSIONS, useSessionStore } from "@insightql/auth";
import { QEmptyState, QErrorState, QStatusTag } from "@insightql/ui";

import { formatDateTime } from "../utils/format";

const session = useSessionStore();

const datasources = ref<SemanticDatasource[]>([]);
const datasourceId = ref<number | null>(null);
const versions = ref<ModelVersion[]>([]);
const detail = ref<ModelVersionDetail | null>(null);
const editor = ref("");
const editorError = ref("");
const loading = ref(false);
const busy = ref(false);
const failure = ref("");
const notice = ref("");

const publishOpen = ref(false);
const publishChangelog = ref("");
const publishError = ref("");

const canPublish = computed(() => session.hasPermission(PERMISSIONS.semanticPublish));
const publishedVersion = computed(
  () => versions.value.find((item) => item.status === "published") ?? null,
);

/** 草稿的 diff 是「相对生效版本」，历史版本是「相对上一版」，后端已算好。 */
const diffGroups = computed(() => {
  const diff = detail.value?.diff;
  if (!diff) {
    return [];
  }
  const labels: Array<[keyof MdlDiff, string]> = [
    ["metrics", "指标"],
    ["entities", "实体"],
    ["dimensions", "维度"],
    ["hierarchies", "层级"],
    ["synonyms", "同义词"],
  ];
  return labels
    .map(([key, label]) => ({ key, label, entries: diff[key] ?? [] }))
    .filter((group) => group.entries.length > 0);
});

const impactMetrics = computed(() =>
  (detail.value?.diff?.metrics ?? []).map((entry) => entry.key),
);

const diffTotal = computed(() =>
  diffGroups.value.reduce((total, group) => total + group.entries.length, 0),
);

function diffFields(entry: MdlDiffEntry): string[] {
  return entry.fields ?? [];
}

function describeError(cause: unknown): string {
  if (cause instanceof ApiError) {
    const errors = cause.details["errors"];
    if (Array.isArray(errors) && errors.length) {
      return errors.map((item) => String(item)).join("；");
    }
    return cause.message;
  }
  return cause instanceof Error ? cause.message : "操作失败，请稍后重试";
}

function kindLabel(kind: MdlDiffEntry["kind"]): string {
  return kind === "added" ? "新增" : kind === "removed" ? "删除" : "改动";
}

function kindTone(kind: MdlDiffEntry["kind"]): "success" | "danger" | "warning" {
  return kind === "added" ? "success" : kind === "removed" ? "danger" : "warning";
}

async function loadDatasources(): Promise<void> {
  try {
    datasources.value = await listSemanticDatasources();
    datasourceId.value = datasources.value[0]?.id ?? null;
    if (!datasources.value.length) {
      failure.value = "还没有启用的数据源，先接入并同步元数据";
    }
  } catch (cause) {
    failure.value = `数据源加载失败：${describeError(cause)}`;
  }
}

async function loadVersions(): Promise<void> {
  if (datasourceId.value === null) {
    return;
  }
  loading.value = true;
  failure.value = "";
  try {
    versions.value = await listSemanticModels(datasourceId.value);
    const target =
      versions.value.find((item) => item.status === "draft") ??
      versions.value.find((item) => item.status === "published") ??
      versions.value[0];
    if (target) {
      await openVersion(target.id);
    } else {
      detail.value = null;
      editor.value = "";
    }
  } catch (cause) {
    failure.value = `版本列表加载失败：${describeError(cause)}`;
  } finally {
    loading.value = false;
  }
}

async function openVersion(modelId: number): Promise<void> {
  try {
    const loaded = await getSemanticModel(modelId);
    detail.value = loaded;
    editor.value = JSON.stringify(loaded.mdl, null, 2);
    editorError.value = "";
  } catch (cause) {
    failure.value = `版本详情加载失败：${describeError(cause)}`;
  }
}

async function createDraft(): Promise<void> {
  if (datasourceId.value === null) {
    return;
  }
  busy.value = true;
  failure.value = "";
  notice.value = "";
  try {
    const created = await createSemanticDraft(
      datasourceId.value,
      "从当前生效版本复制草稿",
    );
    notice.value = `已创建草稿 v${created.version}，改完指标口径后发布`;
    await loadVersions();
    await openVersion(created.id);
  } catch (cause) {
    failure.value = `创建草稿失败：${describeError(cause)}`;
  } finally {
    busy.value = false;
  }
}

function parseEditor(): MdlDocument | null {
  try {
    const parsed: unknown = JSON.parse(editor.value);
    if (typeof parsed !== "object" || parsed === null) {
      throw new Error("MDL 必须是 JSON 对象");
    }
    return parsed as MdlDocument;
  } catch (cause) {
    editorError.value = cause instanceof Error ? cause.message : "JSON 解析失败";
    return null;
  }
}

async function saveDraft(): Promise<void> {
  const mdl = parseEditor();
  if (!mdl || !detail.value) {
    return;
  }
  busy.value = true;
  failure.value = "";
  notice.value = "";
  try {
    const saved = await updateSemanticDraft(detail.value.id, mdl, detail.value.version);
    detail.value = saved;
    editor.value = JSON.stringify(saved.mdl, null, 2);
    editorError.value = "";
    notice.value = "草稿已保存；发布后新口径才对问数生效";
    await refreshVersionsOnly();
  } catch (cause) {
    failure.value = `保存失败：${describeError(cause)}`;
    if (cause instanceof ApiError && cause.code === "SEMANTIC_VERSION_CONFLICT") {
      await loadVersions();
    }
  } finally {
    busy.value = false;
  }
}

async function refreshVersionsOnly(): Promise<void> {
  if (datasourceId.value === null) {
    return;
  }
  versions.value = await listSemanticModels(datasourceId.value);
}

function openPublish(): void {
  publishChangelog.value = "";
  publishError.value = "";
  publishOpen.value = true;
}

async function confirmPublish(): Promise<void> {
  if (!detail.value) {
    return;
  }
  if (publishChangelog.value.trim().length < 4) {
    publishError.value = "变更说明至少 4 个字，审计与回滚要靠它追溯";
    return;
  }
  busy.value = true;
  publishError.value = "";
  try {
    const result = await publishSemanticModel(
      detail.value.id,
      publishChangelog.value.trim(),
      publishedVersion.value?.version,
    );
    publishOpen.value = false;
    const changedMetrics = result.changed_metrics ?? [];
    notice.value = `已发布 v${result.version.version}，受影响指标：${
      changedMetrics.length ? changedMetrics.join("、") : "无"
    }；5 分钟内新问数走新口径，进行中的请求保持旧版`;
    await loadVersions();
    await openVersion(result.version.id);
  } catch (cause) {
    publishError.value = describeError(cause);
  } finally {
    busy.value = false;
  }
}

async function rollback(): Promise<void> {
  if (!detail.value) {
    return;
  }
  const changelog = window.prompt(
    `回滚到 v${detail.value.version} 会以它为准发布一个新版本，请输入变更说明（至少 4 字）：`,
  );
  if (changelog === null) {
    return;
  }
  if (changelog.trim().length < 4) {
    failure.value = "回滚也需要填写变更说明";
    return;
  }
  busy.value = true;
  failure.value = "";
  notice.value = "";
  try {
    const result = await rollbackSemanticModel(detail.value.id, changelog.trim());
    notice.value = result.rolled_back
      ? `已回滚：以 v${detail.value.version} 为准发布 v${result.version.version}`
      : `当前生效口径与该版本一致（v${result.version.version}），无需重复回滚`;
    await loadVersions();
    await openVersion(result.version.id);
  } catch (cause) {
    failure.value = `回滚失败：${describeError(cause)}`;
  } finally {
    busy.value = false;
  }
}

async function discardDraft(): Promise<void> {
  if (!detail.value) {
    return;
  }
  if (!window.confirm(`删除草稿 v${detail.value.version}？未发布的改动会全部丢失。`)) {
    return;
  }
  busy.value = true;
  try {
    await deleteSemanticDraft(detail.value.id);
    notice.value = "草稿已删除";
    await loadVersions();
  } catch (cause) {
    failure.value = `删除草稿失败：${describeError(cause)}`;
  } finally {
    busy.value = false;
  }
}

watch(datasourceId, () => {
  detail.value = null;
  editor.value = "";
  void loadVersions();
});

onMounted(loadDatasources);
</script>

<template>
  <section class="stack">
    <header class="page-head">
      <div>
        <h1>语义模型</h1>
        <p class="page-head__hint">
          MDL 是唯一口径来源：指标只能引用已声明的聚合表达式，发布前的 diff 就是这次改动会影响的所有指标；
          发布后 30 分钟内缓存生效、发布即失效。
        </p>
      </div>
      <div class="page-head__actions">
        <select
          v-if="datasources.length"
          v-model.number="datasourceId"
          class="select"
        >
          <option
            v-for="item in datasources"
            :key="item.id"
            :value="item.id"
          >
            {{ item.name }} · {{ item.code }}
          </option>
        </select>
        <button
          type="button"
          class="btn btn--ghost"
          :disabled="loading || datasourceId === null"
          @click="loadVersions"
        >
          {{ loading ? "刷新中…" : "刷新" }}
        </button>
        <button
          type="button"
          class="btn"
          :disabled="busy || datasourceId === null || versions.some((item) => item.status === 'draft')"
          @click="createDraft"
        >
          新建草稿
        </button>
      </div>
    </header>

    <p
      v-if="notice"
      class="banner banner--ok"
      role="status"
    >
      {{ notice }}
    </p>
    <p
      v-if="failure"
      class="banner banner--error"
      role="alert"
    >
      {{ failure }}
    </p>

    <QErrorState
      v-if="failure && !versions.length"
      title="语义模型加载失败"
      :message="failure"
      @retry="loadVersions"
    />

    <QEmptyState
      v-else-if="!versions.length && !loading"
      title="还没有语义模型"
      description="新建第一份草稿：实体、维度、指标口径、层级与同义词都在一份 MDL 里，发布后生成才有可引用的指标。"
    >
      <template #action>
        <button
          type="button"
          class="btn"
          :disabled="datasourceId === null"
          @click="createDraft"
        >
          新建第一份草稿
        </button>
      </template>
    </QEmptyState>

    <div
      v-else
      class="layout"
    >
      <aside class="versions">
        <p class="versions__title">
          版本（{{ versions.length }}）
        </p>
        <button
          v-for="item in versions"
          :key="item.id"
          type="button"
          class="version"
          :class="{ 'version--active': detail?.id === item.id }"
          @click="openVersion(item.id)"
        >
          <span class="version__head">
            <strong>v{{ item.version }}</strong>
            <QStatusTag
              :tone="item.status === 'published' ? 'success' : item.status === 'draft' ? 'warning' : 'neutral'"
              :label="item.status === 'published' ? '生效' : item.status === 'draft' ? '草稿' : '归档'"
              dot
            />
          </span>
          <span class="version__meta">
            {{ item.metric_count }} 指标 · {{ item.join_path_count }} Join
          </span>
          <span class="version__meta">
            {{ item.published_at ? formatDateTime(item.published_at) : formatDateTime(item.created_at) }}
          </span>
        </button>
      </aside>

      <div
        v-if="detail"
        class="editor-panel"
      >
        <header class="card__head">
          <div>
            <h2>v{{ detail.version }} · {{ detail.status === "draft" ? "草稿" : detail.status === "published" ? "生效中" : "归档" }}</h2>
            <p class="card__meta">
              {{ detail.changelog || "暂无变更说明" }}
              <template v-if="detail.published_by">
                · {{ detail.published_by }} 发布于 {{ formatDateTime(detail.published_at) }}
              </template>
            </p>
          </div>
          <div class="card__head-right">
            <QStatusTag
              :tone="diffTotal ? 'warning' : 'neutral'"
              :label="diffTotal ? `相对上一版 ${diffTotal} 处变更` : '与上一版一致'"
            />
          </div>
        </header>

        <div class="diff-grid">
          <div
            v-for="group in diffGroups"
            :key="group.key"
            class="diff-card"
          >
            <p class="diff-card__title">
              {{ group.label }}
            </p>
            <ul>
              <li
                v-for="entry in group.entries"
                :key="`${group.key}-${entry.kind}-${entry.key}`"
              >
                <QStatusTag
                  :tone="kindTone(entry.kind)"
                  :label="kindLabel(entry.kind)"
                />
                <code>{{ entry.key }}</code>
                <span
                  v-if="diffFields(entry).length"
                  class="diff-card__fields"
                >{{ diffFields(entry).join("、") }}</span>
              </li>
            </ul>
          </div>
          <p
            v-if="!diffGroups.length"
            class="hint"
          >
            这份 MDL 与对比基准完全一致，发布不会改变任何口径。
          </p>
        </div>

        <p
          v-if="impactMetrics.length"
          class="impact"
        >
          <strong>受影响指标：</strong>{{ impactMetrics.join("、") }}
        </p>

        <div class="editor">
          <label
            class="editor__label"
            for="mdl-editor"
          >MDL 正文（JSON）</label>
          <textarea
            id="mdl-editor"
            v-model="editor"
            class="editor__area"
            spellcheck="false"
            :readonly="detail.status !== 'draft'"
            rows="22"
          />
          <p
            v-if="editorError"
            class="banner banner--error"
          >
            {{ editorError }}
          </p>
        </div>

        <div class="editor__actions">
          <template v-if="detail.status === 'draft'">
            <button
              type="button"
              class="btn btn--ghost"
              :disabled="busy"
              @click="saveDraft"
            >
              保存草稿
            </button>
            <button
              type="button"
              class="btn btn--ghost"
              :disabled="busy"
              @click="discardDraft"
            >
              删除草稿
            </button>
            <button
              v-if="canPublish"
              type="button"
              class="btn"
              :disabled="busy"
              @click="openPublish"
            >
              发布
            </button>
            <span
              v-else
              class="hint"
            >没有发布权限（text2sql:semantic:publish），可以继续保存草稿</span>
          </template>
          <template v-else>
            <button
              v-if="canPublish"
              type="button"
              class="btn btn--ghost"
              :disabled="busy"
              @click="rollback"
            >
              以 v{{ detail.version }} 为准回滚
            </button>
            <span class="hint">已发布版本只读；要改口径请新建草稿</span>
          </template>
        </div>
      </div>
    </div>

    <div
      v-if="publishOpen"
      class="modal"
      role="dialog"
      aria-modal="true"
    >
      <div class="modal__body">
        <h2>确认发布 v{{ detail?.version }}</h2>
        <p class="hint">
          发布后立即生效：新请求走新口径，缓存主动失效；进行中的请求继续用旧版。请确认 diff 与受影响指标：
        </p>
        <div class="modal__summary">
          <span>变更 {{ diffTotal }} 处</span>
          <span>受影响指标 {{ impactMetrics.length ? impactMetrics.join("、") : "无" }}</span>
        </div>
        <label
          class="editor__label"
          for="publish-changelog"
        >变更说明（必填，进审计）</label>
        <textarea
          id="publish-changelog"
          v-model="publishChangelog"
          class="editor__area"
          rows="3"
          placeholder="例如：GMV 改为扣除退款后的净额口径，原因见运营周会 12/08"
        />
        <p
          v-if="publishError"
          class="banner banner--error"
        >
          {{ publishError }}
        </p>
        <div class="modal__actions">
          <button
            type="button"
            class="btn btn--ghost"
            :disabled="busy"
            @click="publishOpen = false"
          >
            取消
          </button>
          <button
            type="button"
            class="btn"
            :disabled="busy"
            @click="confirmPublish"
          >
            {{ busy ? "发布中…" : "确认发布" }}
          </button>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.stack {
  display: flex;
  flex-direction: column;
  gap: var(--iq-space-4);
}

.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--iq-space-4);
}

.page-head h1 {
  margin: 0;
  font-size: var(--iq-font-size-xl);
}

.page-head__hint {
  margin: var(--iq-space-1) 0 0;
  max-width: 72ch;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  line-height: 1.6;
}

.page-head__actions {
  display: flex;
  align-items: center;
  gap: var(--iq-space-2);
}

.select {
  padding: 7px 10px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  background: var(--iq-color-surface);
  font-size: var(--iq-font-size-sm);
}

.btn {
  border: 1px solid transparent;
  border-radius: var(--iq-radius-sm);
  padding: 8px 16px;
  background: var(--iq-color-primary);
  color: #fff;
  font-size: var(--iq-font-size-sm);
  cursor: pointer;
}

.btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.btn--ghost {
  background: var(--iq-color-surface);
  border-color: var(--iq-color-border-strong);
  color: var(--iq-color-text);
}

.banner {
  margin: 0;
  padding: 8px 12px;
  border-radius: var(--iq-radius-sm);
  font-size: var(--iq-font-size-sm);
}

.banner--ok {
  background: var(--iq-color-success-soft);
  color: var(--iq-color-success);
}

.banner--error {
  background: var(--iq-color-danger-soft);
  color: var(--iq-color-danger);
}

.layout {
  display: grid;
  grid-template-columns: 240px minmax(0, 1fr);
  gap: var(--iq-space-4);
  align-items: start;
}

.versions {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: var(--iq-space-3);
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
}

.versions__title {
  margin: 0 0 var(--iq-space-1);
  color: var(--iq-color-text-muted);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}

.version {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 10px;
  border: 1px solid transparent;
  border-radius: var(--iq-radius-sm);
  background: none;
  text-align: left;
  cursor: pointer;
}

.version:hover {
  background: var(--iq-color-surface-muted);
}

.version--active {
  border-color: var(--iq-color-primary);
  background: var(--iq-color-primary-soft);
}

.version__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--iq-space-2);
  font-size: var(--iq-font-size-sm);
}

.version__meta {
  color: var(--iq-color-text-muted);
  font-size: 11px;
}

.editor-panel {
  padding: var(--iq-space-4) var(--iq-space-5) var(--iq-space-5);
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
  box-shadow: var(--iq-shadow-sm);
}

.card__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--iq-space-3);
}

.card__head h2 {
  margin: 0;
  font-size: var(--iq-font-size-md);
}

.card__meta {
  margin: 4px 0 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.card__head-right {
  display: flex;
  align-items: center;
  gap: var(--iq-space-2);
}

.diff-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: var(--iq-space-3);
  margin-top: var(--iq-space-4);
}

.diff-card {
  padding: var(--iq-space-3);
  border: 1px dashed var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
}

.diff-card__title {
  margin: 0 0 var(--iq-space-2);
  font-size: var(--iq-font-size-sm);
  font-weight: 600;
}

.diff-card ul {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: var(--iq-font-size-xs);
}

.diff-card li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.diff-card code {
  font-family: var(--iq-font-mono);
  font-size: 11px;
}

.diff-card__fields {
  color: var(--iq-color-warning);
  font-size: 11px;
}

.impact {
  margin: var(--iq-space-3) 0 0;
  padding: 8px 12px;
  border-radius: var(--iq-radius-sm);
  background: var(--iq-color-warning-soft);
  color: var(--iq-color-warning);
  font-size: var(--iq-font-size-sm);
}

.editor {
  margin-top: var(--iq-space-4);
}

.editor__label {
  display: block;
  margin-bottom: 6px;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.editor__area {
  width: 100%;
  padding: var(--iq-space-3);
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  font-family: var(--iq-font-mono);
  font-size: 12px;
  line-height: 1.6;
  resize: vertical;
}

.editor__actions {
  display: flex;
  align-items: center;
  gap: var(--iq-space-2);
  margin-top: var(--iq-space-3);
}

.hint {
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  line-height: 1.6;
}

.modal {
  position: fixed;
  inset: 0;
  z-index: 40;
  display: grid;
  place-items: center;
  padding: var(--iq-space-4);
  background: rgb(15 23 42 / 45%);
}

.modal__body {
  width: min(640px, 100%);
  padding: var(--iq-space-5);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
  box-shadow: var(--iq-shadow-lg);
}

.modal__body h2 {
  margin: 0;
  font-size: var(--iq-font-size-lg);
}

.modal__summary {
  display: flex;
  gap: var(--iq-space-4);
  margin: var(--iq-space-3) 0;
  padding: 8px 12px;
  border-radius: var(--iq-radius-sm);
  background: var(--iq-color-surface-muted);
  font-size: var(--iq-font-size-sm);
}

.modal__actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--iq-space-2);
  margin-top: var(--iq-space-4);
}

@media (max-width: 1000px) {
  .layout {
    grid-template-columns: 1fr;
  }

  .page-head {
    flex-direction: column;
  }
}
</style>