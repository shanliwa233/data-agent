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
    <header class="page-actions">
      <span class="xs muted">MDL 是唯一口径来源 · 发布前 diff 即影响面</span>
      <div class="spacer" />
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
        class="btn"
        :disabled="loading || datasourceId === null"
        @click="loadVersions"
      >
        {{ loading ? "刷新中…" : "刷新" }}
      </button>
      <button
        type="button"
        class="btn pri"
        :disabled="busy || datasourceId === null || versions.some((item) => item.status === 'draft')"
        @click="createDraft"
      >
        新建草稿
      </button>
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
          class="btn pri"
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
              class="btn ghost"
              :disabled="busy"
              @click="saveDraft"
            >
              保存草稿
            </button>
            <button
              type="button"
              class="btn ghost"
              :disabled="busy"
              @click="discardDraft"
            >
              删除草稿
            </button>
            <button
              v-if="canPublish"
              type="button"
              class="btn pri"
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
              class="btn ghost"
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
            class="btn ghost"
            :disabled="busy"
            @click="publishOpen = false"
          >
            取消
          </button>
          <button
            type="button"
            class="btn pri"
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
  gap: 14px;
}

.select {
  height: 30px;
  padding: 0 9px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  background: #fff;
  color: var(--iq-color-text);
  font-size: 12px;
  outline: none;
}

.select:focus {
  border-color: #a5b4fc;
  box-shadow: var(--iq-focus-ring);
}

.banner {
  margin: 0;
  padding: 9px 12px;
  border: 1px solid transparent;
  border-radius: var(--iq-radius-sm);
  font-size: 11.5px;
  line-height: 1.6;
}

.banner--ok {
  border-color: #a7f3d0;
  background: #ecfdf5;
  color: var(--iq-color-success);
}

.banner--error {
  border-color: #fecaca;
  background: #fef2f2;
  color: var(--iq-color-danger);
}

.layout {
  display: grid;
  grid-template-columns: 224px minmax(0, 1fr);
  gap: 14px;
  align-items: start;
}

.versions {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 10px;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
}

.versions__title {
  margin: 0 0 3px;
  padding: 0 2px;
  color: var(--iq-color-text-muted);
  font-size: 10px;
  font-weight: 500;
  letter-spacing: 0.1em;
  text-transform: uppercase;
}

.version {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 9px;
  border: 1px solid transparent;
  border-radius: var(--iq-radius-sm);
  background: none;
  text-align: left;
  cursor: pointer;
}

.version:hover {
  background: #f8fafc;
}

.version--active {
  border-color: #c7d2fe;
  background: var(--iq-color-primary-soft);
}

.version__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
}

.version__meta {
  color: var(--iq-color-text-faint);
  font-size: 10.5px;
}

.editor-panel {
  padding: 14px 16px;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
}

.card__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.card__head h2 {
  margin: 0;
  font-size: 12.5px;
  font-weight: 600;
}

.card__meta {
  margin: 3px 0 0;
  color: var(--iq-color-text-muted);
  font-size: 11px;
  line-height: 1.6;
}

.card__head-right {
  display: flex;
  flex: none;
  align-items: center;
  gap: 8px;
}

.diff-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(196px, 1fr));
  gap: 10px;
  margin-top: 12px;
}

.diff-card {
  padding: 10px 12px;
  border: 1px solid var(--iq-color-border-soft);
  border-radius: var(--iq-radius-sm);
  background: #fbfcfd;
}

.diff-card__title {
  margin: 0 0 7px;
  color: var(--iq-color-text-muted);
  font-size: 10px;
  font-weight: 500;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.diff-card ul {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: 11.5px;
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
  color: var(--iq-color-text);
}

.diff-card__fields {
  color: var(--iq-color-warning);
  font-size: 10.5px;
}

.impact {
  margin: 12px 0 0;
  padding: 8px 11px;
  border: 1px solid #fde68a;
  border-radius: var(--iq-radius-sm);
  background: #fffbeb;
  color: var(--iq-color-warning);
  font-size: 11.5px;
}

.editor {
  margin-top: 12px;
}

.editor__label {
  display: block;
  margin-bottom: 5px;
  color: var(--iq-color-text-muted);
  font-size: 10.5px;
  letter-spacing: 0.04em;
}

.editor__area {
  width: 100%;
  padding: 11px 13px;
  border: 1px solid #1e293b;
  border-radius: var(--iq-radius-sm);
  background: var(--iq-code-bg);
  color: var(--iq-code-text);
  font-family: var(--iq-font-mono);
  font-size: 11.5px;
  line-height: 1.75;
  resize: vertical;
  outline: none;
}

.editor__area:focus {
  border-color: #4338ca;
}

.editor__actions {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 12px;
}

.hint {
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: 11.5px;
  line-height: 1.6;
}

.modal {
  position: fixed;
  inset: 0;
  z-index: 40;
  display: grid;
  place-items: center;
  padding: 16px;
  background: rgb(15 23 42 / 45%);
}

.modal__body {
  width: min(600px, 100%);
  padding: 18px 20px;
  border-radius: var(--iq-radius-lg);
  background: var(--iq-color-surface);
  box-shadow: var(--iq-shadow-lg);
}

.modal__body h2 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
}

.modal__summary {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  margin: 10px 0 12px;
  padding: 8px 11px;
  border-radius: var(--iq-radius-sm);
  background: #fafbfd;
  color: var(--iq-color-text-muted);
  font-size: 11.5px;
}

.modal__actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 14px;
}

@media (max-width: 1000px) {
  .layout {
    grid-template-columns: 1fr;
  }
}
</style>
