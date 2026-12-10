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
  gap: 6px;
  padding: 32px 16px;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  text-align: center;
}

.iq-empty__mark {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border: 1px dashed var(--iq-color-border-strong);
  border-radius: 50%;
  color: var(--iq-color-text-faint);
  font-size: var(--iq-font-size-lg);
}

.iq-empty__title {
  margin: 0;
  color: var(--iq-color-text);
  font-size: var(--iq-font-size-sm);
  font-weight: 500;
}

.iq-empty__description {
  margin: 0;
  max-width: 46ch;
  line-height: 1.6;
}

.iq-empty__action {
  margin-top: 4px;
}
</style>
