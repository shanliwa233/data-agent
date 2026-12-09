import vue from "@vitejs/plugin-vue";
import { ElementPlusResolver } from "unplugin-vue-components/resolvers";
import AutoImport from "unplugin-auto-import/vite";
import Components from "unplugin-vue-components/vite";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [
    vue(),
    // 按需引入：模板里写 <el-form> 自动注册并带上对应样式，
    // 不执行 app.use(ElementPlus)，避免把整包（约 325 kB gzip）塞进首屏。
    AutoImport({
      resolvers: [ElementPlusResolver()],
      dts: "src/auto-imports.d.ts",
    }),
    Components({
      // 只认 resolver 解析出来的 Element Plus 组件，不扫描 ./src/components 自动全局注册：
      // 本地组件仍走显式 import，避免"同名组件从哪来"说不清。
      dirs: [],
      resolvers: [ElementPlusResolver({ importStyle: "css" })],
      dts: "src/components.d.ts",
    }),
  ],
  server: { port: 5173, strictPort: true },
});