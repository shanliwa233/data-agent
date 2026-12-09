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
.iq-tag {
  display: inline-flex;
  align-items: center;
  gap: var(--iq-space-1);
  border: 1px solid transparent;
  border-radius: var(--iq-radius-pill);
  padding: 2px var(--iq-space-2);
  font-size: var(--iq-font-size-xs);
  line-height: 20px;
  white-space: nowrap;
}

.iq-tag__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}

.iq-tag--success {
  color: var(--iq-color-success);
  background: var(--iq-color-success-soft);
}

.iq-tag--warning {
  color: var(--iq-color-warning);
  background: var(--iq-color-warning-soft);
}

.iq-tag--danger {
  color: var(--iq-color-danger);
  background: var(--iq-color-danger-soft);
}

.iq-tag--info {
  color: var(--iq-color-info);
  background: var(--iq-color-info-soft);
}

.iq-tag--neutral {
  color: var(--iq-color-neutral);
  background: var(--iq-color-neutral-soft);
}
</style>
