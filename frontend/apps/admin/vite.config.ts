import vue from "@vitejs/plugin-vue";
import { defineConfig } from "vite";

/**
 * 开发期把管理接口与登录页代理到认证中心（8081）：
 * 浏览器视角下全部同源，Cookie（JSESSIONID / XSRF-TOKEN）与会话才成立，
 * 也避免为管理台单独开 CORS。
 */
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5174,
    strictPort: true,
    proxy: {
      "/api": "http://localhost:8081",
      "/login": "http://localhost:8081",
      "/logout": "http://localhost:8081",
      "/oauth": "http://localhost:8081",
      "/css": "http://localhost:8081",
    },
  },
});