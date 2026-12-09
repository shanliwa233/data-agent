<script setup lang="ts">
withDefaults(
  defineProps<{
    title?: string;
    description?: string;
  }>(),
  {
    title: "暂无数据",
    description: "",
  },
);
</script>

<template>
  <div class="iq-empty">
    <div
      class="iq-empty__mark"
      aria-hidden="true"
    >
      ∅
    </div>
    <p class="iq-empty__title">
      {{ title }}
    </p>
    <p
      v-if="description"
      class="iq-empty__description"
    >
      {{ description }}
    </p>
    <div
      v-if="$slots.action"
      class="iq-empty__action"
    >
      <slot name="action" />
    </div>
  </div>
</template>

<style scoped>
.iq-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--iq-space-2);
  padding: var(--iq-space-7) var(--iq-space-4);
  text-align: center;
  color: var(--iq-color-text-muted);
}

.iq-empty__mark {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  border: 1px dashed var(--iq-color-border-strong);
  border-radius: var(--iq-radius-pill);
  font-size: var(--iq-font-size-xl);
}

.iq-empty__title {
  margin: 0;
  color: var(--iq-color-text);
  font-size: var(--iq-font-size-md);
}

.iq-empty__description {
  margin: 0;
  max-width: 48ch;
  font-size: var(--iq-font-size-sm);
}

.iq-empty__action {
  margin-top: var(--iq-space-2);
}
</style>
