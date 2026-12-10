<script setup lang="ts">
withDefaults(
  defineProps<{
    title?: string;
    message?: string;
    code?: string;
    retryable?: boolean;
  }>(),
  {
    title: "请求失败",
    message: "",
    code: "",
    retryable: true,
  },
);

const emit = defineEmits<{
  retry: [];
}>();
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
  color: var(--iq-color-danger);
  font-family: var(--iq-font-mono);
  font-size: var(--iq-font-size-xs);
  font-weight: 400;
}

.iq-error__message {
  margin: 2px 0 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  line-height: 1.6;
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
