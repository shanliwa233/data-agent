<script setup lang="ts">
import { onLaunch } from "@dcloudio/uni-app";
import { restoreSession } from "./stores/session";

/** 冷启动只做一件事：用存下来的 refresh 换回内存令牌；失败就是未登录，不弹错误。 */
onLaunch(() => {
  void restoreSession();
});
</script>

<style>
page {
  background: #f4f6f8;
  color: #0f172a;
  font-size: 13px;
}

.iq-page {
  min-height: 100vh;
  padding: 12px 12px 24px;
  box-sizing: border-box;
}

.iq-card {
  background: #ffffff;
  border: 1px solid #e6e9ef;
  border-radius: 10px;
  padding: 12px;
  margin-bottom: 10px;
}

.iq-title {
  font-size: 16px;
  font-weight: 600;
}

.iq-sub {
  color: #64748b;
  font-size: 12px;
}

.iq-primary {
  background: #4f46e5;
  color: #ffffff;
  border-radius: 7px;
  font-size: 14px;
  height: 42px;
  line-height: 42px;
  text-align: center;
}

.iq-ghost {
  border: 1px solid #e6e9ef;
  border-radius: 7px;
  color: #0f172a;
  height: 40px;
  line-height: 40px;
  text-align: center;
  background: #ffffff;
}
</style>