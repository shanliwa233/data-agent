import { createPinia } from "pinia";
import { createApp } from "vue";

import { onForbidden, onUnauthorized } from "@insightql/api";
import { useSessionStore } from "@insightql/auth";

import App from "./App.vue";
import { router } from "./router";
import "@insightql/ui/tokens.css";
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

onForbidden(() => {
  session.error = "当前账号无权限执行该操作（AUTHZ_DENIED）";
});

app.mount("#app");
