import { createPinia } from "pinia";
import { createApp } from "vue";

import { onForbidden, onUnauthorized } from "@insightql/api";
import { useSessionStore } from "@insightql/auth";

import App from "./App.vue";
import { router } from "./router";
import "@insightql/ui/tokens.css";
import "@insightql/ui/base.css";
import "./styles.css";

const app = createApp(App);
const pinia = createPinia();
app.use(pinia).use(router);

const session = useSessionStore(pinia);

onUnauthorized(() => {
  session.clear();
  if (window.location.pathname !== "/") {
    window.location.assign("/?login=required");
  }
});

onForbidden((error) => {
  // 403 的 details 里有 permission / policy_hash：会话记下来，由 App.vue 的抽屉告诉用户缺什么。
  const permission = error.details["permission"];
  session.error = error.message;
  if (typeof permission === "string" && permission) {
    void session.handleDenied(permission);
  }
});

app.mount("#app");
