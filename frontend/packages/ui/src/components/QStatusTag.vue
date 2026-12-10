<script setup lang="ts">
import { computed } from "vue";

import type { StatusTone } from "../types";

const props = withDefaults(
  defineProps<{
    tone?: StatusTone;
    label?: string;
    dot?: boolean;
  }>(),
  {
    tone: "neutral",
    label: "",
    dot: false,
  },
);

const toneClass = computed(() => `iq-tag iq-tag--${props.tone}`);
</script>

<template>
  <span
    :class="toneClass"
    role="status"
  >
    <span
      v-if="dot"
      class="iq-tag__dot"
      aria-hidden="true"
    />
    <slot>{{ label }}</slot>
  </span>
</template>

<style scoped>
/* 与原型 .tag 一致：5px 圆角、10.5px、浅底 + 同色描边 */
.iq-tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 7px;
  border: 1px solid var(--iq-color-primary-border);
  border-radius: 5px;
  background: var(--iq-color-primary-soft);
  color: var(--iq-color-primary-strong);
  font-size: 10.5px;
  font-weight: 500;
  line-height: 16px;
  white-space: nowrap;
}

.iq-tag__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}

.iq-tag--success {
  border-color: var(--iq-color-success-border);
  background: var(--iq-color-success-soft);
  color: var(--iq-color-success);
}

.iq-tag--warning {
  border-color: var(--iq-color-warning-border);
  background: var(--iq-color-warning-soft);
  color: var(--iq-color-warning);
}

.iq-tag--danger {
  border-color: var(--iq-color-danger-border);
  background: var(--iq-color-danger-soft);
  color: var(--iq-color-danger);
}

.iq-tag--info {
  border-color: var(--iq-color-info-border);
  background: var(--iq-color-info-soft);
  color: var(--iq-color-info);
}

.iq-tag--neutral {
  border-color: var(--iq-color-neutral-border);
  background: var(--iq-color-neutral-soft);
  color: var(--iq-color-neutral);
}
</style>
