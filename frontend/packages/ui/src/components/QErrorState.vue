<script setup lang="ts">
withDefaults(
  defineProps<{
    /** 发生了什么，一句话中文；不要传错误码。 */
    title?: string;
    /** 具体原因，一句话中文。 */
    message?: string;
    /** 下一步怎么做；为空时不渲染这一行。 */
    hint?: string;
    /** 业务码，作为排查用的角标展示，不做标题。 */
    code?: string;
    /** 后端追踪号；给用户复制给管理员用。 */
    traceId?: string | null;
    retryable?: boolean;
  }>(),
  {
    title: "请求失败",
    message: "",
    hint: "",
    code: "",
    traceId: null,
    retryable: true,
  },
);

const emit = defineEmits<{
  retry: [];
}>();

async function copyTrace(traceId: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(traceId);
  } catch {
    // 剪贴板不可用（非 https / 无权限）就算了，文字本身可选中复制
  }
}
</script>

<template>
  <div
    class="iq-error"
    role="alert"
  >
    <div
      class="iq-error__mark"
      aria-hidden="true"
    >
      !
    </div>
    <div class="iq-error__body">
      <p class="iq-error__title">
        {{ title }}
        <span
          v-if="code"
          class="iq-error__code"
        >{{ code }}</span>
      </p>
      <p
        v-if="message"
        class="iq-error__message"
      >
        {{ message }}
      </p>
      <p
        v-if="hint"
        class="iq-error__hint"
      >
        {{ hint }}
      </p>
      <p
        v-if="traceId"
        class="iq-error__trace"
      >
        追踪号
        <button
          type="button"
          class="iq-error__trace-id"
          :title="`复制追踪号 ${traceId}`"
          @click="copyTrace(traceId)"
        >
          {{ traceId }}
        </button>
      </p>
    </div>
    <button
      v-if="retryable"
      type="button"
      class="iq-error__retry"
      @click="emit('retry')"
    >
      <slot name="action">
        重试
      </slot>
    </button>
  </div>
</template>

<style scoped>
.iq-error {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid var(--iq-color-danger-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-danger-soft);
  color: var(--iq-color-danger);
}

.iq-error__mark {
  display: grid;
  flex: 0 0 18px;
  place-items: center;
  height: 18px;
  margin-top: 1px;
  border-radius: 50%;
  background: #fee2e2;
  font-size: var(--iq-font-size-xs);
  font-weight: 700;
}

.iq-error__body {
  flex: 1;
  min-width: 0;
}

.iq-error__title {
  margin: 0;
  color: var(--iq-color-text);
  font-size: var(--iq-font-size-sm);
  font-weight: 600;
}

.iq-error__code {
  margin-left: 6px;
  padding: 0 4px;
  border: 1px solid var(--iq-color-border);
  border-radius: 4px;
  color: var(--iq-color-text-muted);
  font-family: var(--iq-font-mono);
  font-size: 10px;
  font-weight: 400;
  vertical-align: 1px;
}

.iq-error__message {
  margin: 2px 0 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  line-height: 1.6;
}

.iq-error__hint {
  margin: 2px 0 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
  line-height: 1.6;
}

.iq-error__trace {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 6px 0 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.iq-error__trace-id {
  padding: 0;
  border: 0;
  background: none;
  color: var(--iq-color-text-muted);
  font-family: var(--iq-font-mono);
  font-size: var(--iq-font-size-xs);
  text-decoration: underline dotted;
  cursor: pointer;
}

.iq-error__trace-id:hover {
  color: var(--iq-color-text);
}

.iq-error__retry {
  flex: 0 0 auto;
  height: 26px;
  padding: 0 10px;
  border: 1px solid var(--iq-color-danger-border);
  border-radius: 6px;
  background: var(--iq-color-surface);
  color: var(--iq-color-danger);
  font-size: var(--iq-font-size-xs);
  cursor: pointer;
}

.iq-error__retry:hover {
  border-color: var(--iq-color-danger);
}
</style>