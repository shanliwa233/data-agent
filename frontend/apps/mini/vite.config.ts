import { defineConfig, type PluginOption } from "vite";
import uniModule from "@dcloudio/vite-plugin-uni";

/**
 * uni-app 3 的构建入口：H5 预检与微信小程序共用一份源码，不写平台分支逻辑。
 *
 * `@dcloudio/vite-plugin-uni` 是 CJS（`exports.default = uniPlugin`），在 ESM 配置里
 * 默认导入拿到的是 `{ default: fn }`，必须再取一层，否则报 `uni is not a function`。
 */
const uni = (uniModule as unknown as { default: () => PluginOption }).default
  ? (uniModule as unknown as { default: () => PluginOption }).default
  : (uniModule as unknown as () => PluginOption);

export default defineConfig({
  plugins: [uni()],
  server: { port: 5175 },
});