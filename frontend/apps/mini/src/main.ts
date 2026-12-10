import { createSSRApp } from "vue";
import App from "./App.vue";

/** uni-app 3 固定入口：必须是 `createSSRApp`，H5 与小程序共用。 */
export function createApp() {
  const app = createSSRApp(App);
  return { app };
}