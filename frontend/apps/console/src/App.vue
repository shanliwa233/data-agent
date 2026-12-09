<script setup lang="ts">
import { RouterView } from "vue-router";

import { useSessionStore } from "@insightql/auth";
</script>

<template>
  <div class="page">
    <p
      v-if="useSessionStore().error"
      class="banner"
      role="alert"
    >
      {{ useSessionStore().error }}
      <button
        type="button"
        class="link"
        @click="useSessionStore().error = ''"
      >
        关闭
      </button>
    </p>
    <RouterView />
  </div>
</template>
