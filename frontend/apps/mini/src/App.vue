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
  background: #f5f6f8;
  color: #0f172a;
  font-size: 13px;
  line-height: 1.55;
  font-family: -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif;
}

/* ---------- 页面容器 ---------- */
.iq-page {
  /* H5 里 100vh 是含导航栏与 tabBar 的整屏：直接写 100vh 会多出正好一条
     tabBar 的滚动条（内容看着没满屏却能滚）。这两个变量由 uni-h5 注入，
     小程序端恒为 0px，写法等价于 100vh，不影响原生端。 */
  min-height: calc(100vh - var(--window-top, 0px) - var(--window-bottom, 0px));
  padding: 12px 12px 24px;
  box-sizing: border-box;
}

/* ---------- 卡片 ---------- */
.iq-card,
.mcard {
  background: #ffffff;
  border: 1px solid #eef1f6;
  border-radius: 12px;
  padding: 12px;
  margin-bottom: 10px;
  box-sizing: border-box;
}

.iq-title {
  font-size: 14px;
  font-weight: 600;
  letter-spacing: 0.01em;
}

.iq-sub {
  color: #64748b;
  font-size: 11px;
  line-height: 1.6;
}

/* 原型移动端排版原子：mtitle / xs / sm / b / muted / mono */
.mtitle {
  margin: 14px 2px 8px;
  color: #94a3b8;
  font-size: 11px;
  letter-spacing: 0.04em;
}

.xs {
  font-size: 10.5px;
  line-height: 1.6;
}

.sm {
  font-size: 12px;
}

.b {
  font-weight: 600;
}

.muted {
  color: #64748b;
}

.mono {
  font-family: "SFMono-Regular", Consolas, monospace;
  font-size: 10.5px;
}

/* ---------- 行与头像 ---------- */
.row,
.mrow-line {
  display: flex;
  align-items: center;
  gap: 8px;
}

.spacer {
  flex: 1;
}

.mavatar {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 8px;
  background: #4f46e5;
  color: #ffffff;
  font-size: 10px;
  font-weight: 700;
}

/* ---------- 标签 / 药丸 ---------- */
.tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 7px;
  border: 1px solid #e2e8f0;
  border-radius: 5px;
  background: #f1f5f9;
  color: #475569;
  font-size: 9.5px;
  line-height: 1.6;
  white-space: nowrap;
}

.tag.g {
  border-color: #d1fae5;
  background: #ecfdf5;
  color: #047857;
}

.tag.y {
  border-color: #fef3c7;
  background: #fffbeb;
  color: #b45309;
}

.tag.r {
  border-color: #fee2e2;
  background: #fef2f2;
  color: #b91c1c;
}

.tag.n {
  border-color: #e2e8f0;
  background: #f1f5f9;
  color: #475569;
}

.tag.v {
  border-color: #ede9fe;
  background: #f5f3ff;
  color: #6d28d9;
}

.pill {
  display: inline-block;
  margin: 0 6px 6px 0;
  padding: 5px 10px;
  border: 1px solid #e6e9ef;
  border-radius: 14px;
  background: #ffffff;
  color: #475569;
  font-size: 11px;
  line-height: 1.6;
}

.pill--on {
  border-color: #4f46e5;
  background: #4f46e5;
  color: #ffffff;
}

/* ---------- 按钮 ---------- */
.iq-primary {
  height: 38px;
  border-radius: 8px;
  background: #4f46e5;
  color: #ffffff;
  font-size: 13px;
  font-weight: 500;
  line-height: 38px;
  text-align: center;
}

.iq-ghost {
  height: 36px;
  border: 1px solid #e6e9ef;
  border-radius: 8px;
  background: #ffffff;
  color: #1e293b;
  font-size: 12px;
  line-height: 36px;
  text-align: center;
}

/* ---------- 表格（结果明细） ---------- */
.t {
  width: 100%;
  border-collapse: collapse;
  font-size: 11px;
}
</style>
