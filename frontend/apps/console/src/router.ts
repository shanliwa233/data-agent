import { createRouter, createWebHistory } from "vue-router";
import type { RouteRecordRaw } from "vue-router";

import { PERMISSIONS, useSessionStore } from "@insightql/auth";

import ConsoleLayout from "./layout/ConsoleLayout.vue";

declare module "vue-router" {
  interface RouteMeta {
    title?: string;
    /** 页面副标题：与原型 head 的 sub 同口径，写在路由表里避免每个页面各写一份。 */
    sub?: string;
    /** 页面级权限点；为空表示登录即可访问。 */
    perm?: string;
    /** 是否出现在侧栏菜单（菜单由路由表生成，不手写第二份）。 */
    nav?: boolean;
    /** 侧栏分组，顺序见 ConsoleLayout 的 NAV_GROUPS。 */
    group?: string;
    /** 菜单图标名，对应 components/NavIcon.vue 的 I 表。 */
    icon?: string;
    /** 同组内排序。 */
    navOrder?: number;
  }
}

const routes: RouteRecordRaw[] = [
  {
    path: "/",
    name: "home",
    component: () => import("./views/HomeView.vue"),
    meta: { title: "登录" },
  },
  {
    path: "/",
    component: ConsoleLayout,
    children: [
      {
        path: "chat",
        name: "chat",
        component: () => import("./views/ChatView.vue"),
        meta: {
          title: "对话式问数",
          sub: "Doris 营销分析 · 权限上下文由认证中心实时下发",
          nav: true,
          flush: true,
          perm: PERMISSIONS.chatAsk,
          group: "工作区",
          icon: "chat",
          navOrder: 2,
        },
      },
      {
        path: "history",
        name: "history",
        component: () => import("./views/HistoryView.vue"),
        meta: {
          title: "查询历史",
          sub: "结果回看、重跑与导出（CSV / XLSX）",
          nav: true,
          perm: PERMISSIONS.chatAsk,
          group: "工作区",
          icon: "clock",
          navOrder: 4,
        },
      },
      {
        path: "dashboard",
        name: "dashboard",
        component: () => import("./views/DashboardView.vue"),
        meta: {
          title: "工作台",
          sub: "今日提问、成功率与数据资产概览",
          nav: true,
          group: "工作区",
          icon: "grid",
          navOrder: 1,
        },
      },
      {
        path: "boards",
        name: "boards",
        component: () => import("./views/DashboardBoardView.vue"),
        meta: {
          title: "看板与订阅",
          sub: "看板卡片、定时重跑与订阅管理",
          nav: true,
          perm: PERMISSIONS.chatAsk,
          group: "工作区",
          icon: "chart",
          navOrder: 3,
        },
      },
      {
        path: "semantic",
        name: "semantic",
        component: () => import("./views/SemanticView.vue"),
        meta: {
          title: "语义模型",
          sub: "表、字段与指标口径，准确率的上限由这里决定",
          nav: true,
          perm: PERMISSIONS.semanticEdit,
          group: "知识与语义",
          icon: "layers",
          navOrder: 2,
        },
      },
      {
        path: "knowledge",
        name: "knowledge",
        component: () => import("./views/KnowledgeView.vue"),
        meta: {
          title: "术语与样例",
          sub: "业务术语、值样例与同义词，召回的直接依据",
          nav: true,
          perm: PERMISSIONS.knowledgeManage,
          group: "知识与语义",
          icon: "book",
          navOrder: 3,
        },
      },
      {
        path: "prompts",
        name: "prompts",
        component: () => import("./views/PromptsView.vue"),
        meta: {
          title: "提示词管理",
          sub: "模板库与变量白名单，禁止代码内拼装",
          nav: true,
          perm: PERMISSIONS.semanticEdit,
          group: "模型与提示",
          icon: "book2",
          navOrder: 2,
        },
      },
      {
        path: "models",
        name: "models",
        component: () => import("./views/ModelsView.vue"),
        meta: {
          title: "模型配置",
          sub: "模型路由、降级链路与 KMS 凭据引用",
          nav: true,
          perm: PERMISSIONS.semanticEdit,
          group: "模型与提示",
          icon: "gear",
          navOrder: 1,
        },
      },
      {
        path: "eval",
        name: "eval",
        component: () => import("./views/EvalView.vue"),
        meta: {
          title: "评测中心",
          sub: "私有评测集执行准确率（EX）与回归门禁",
          nav: true,
          perm: PERMISSIONS.evalRun,
          group: "质量与治理",
          icon: "gauge",
          navOrder: 1,
        },
      },
      {
        path: "badcases",
        name: "badcases",
        component: () => import("./views/BadcaseView.vue"),
        meta: {
          title: "Badcase 待办池",
          sub: "反馈归因、责任分派与闭环时长",
          nav: true,
          perm: PERMISSIONS.evalRun,
          group: "质量与治理",
          icon: "bolt",
          navOrder: 2,
        },
      },
      {
        path: "gate",
        name: "gate",
        component: () => import("./views/GateView.vue"),
        meta: {
          title: "门禁与灰度",
          sub: "发布门禁阈值、灰度比例与回滚点",
          nav: true,
          perm: PERMISSIONS.semanticPublish,
          group: "质量与治理",
          icon: "shield",
          navOrder: 3,
        },
      },
      {
        path: "datasources",
        name: "datasources",
        component: () => import("./views/DatasourcesView.vue"),
        meta: {
          title: "数据源",
          sub: "只读接入、Schema 同步与权限列口径",
          nav: true,
          perm: PERMISSIONS.datasourceManage,
          group: "知识与语义",
          icon: "db",
          navOrder: 1,
        },
      },
      {
        path: "datasources/:id(\\d+)/tables",
        name: "datasource-tables",
        component: () => import("./views/DatasourceTablesView.vue"),
        meta: {
          title: "表与字段",
          sub: "表结构、字段注释与敏感列标记",
          perm: PERMISSIONS.datasourceManage,
          group: "知识与语义",
          icon: "db",
        },
      },
      {
        path: "observability",
        name: "observability",
        component: () => import("./views/ObservabilityView.vue"),
        meta: {
          title: "观测大盘",
          sub: "Grafana / Prometheus 只读嵌入 · 审计日志不在此列",
          nav: true,
          perm: PERMISSIONS.auditRead,
          group: "运行与观测",
          icon: "pulse",
          navOrder: 1,
        },
      },
      {
        path: "tracing",
        name: "tracing",
        component: () => import("./views/TracingView.vue"),
        meta: {
          title: "链路与日志",
          sub: "Trace 瀑布与已脱敏运行日志",
          nav: true,
          perm: PERMISSIONS.auditRead,
          group: "运行与观测",
          icon: "term",
          navOrder: 2,
        },
      },
    ],
  },
  {
    path: "/forbidden",
    name: "forbidden",
    component: () => import("./views/ForbiddenView.vue"),
    meta: { title: "无权限" },
  },
  {
    path: "/:pathMatch(.*)*",
    name: "not-found",
    component: () => import("./views/ForbiddenView.vue"),
    meta: { title: "页面不存在" },
  },
];

export const router = createRouter({
  history: createWebHistory(),
  routes,
  scrollBehavior: (_to, _from, savedPosition) => savedPosition ?? { top: 0 },
});

/**
 * 守卫只做两件事：确保有会话、确保有权限点。
 * 无权限路由**不渲染**，直接回 403 页并带上缺失的权限码（不是空白页）。
 */
router.beforeEach(async (to) => {
  if (to.name === "home" || to.name === "forbidden" || to.name === "not-found") {
    return true;
  }

  const session = useSessionStore();
  if (!session.isAuthenticated) {
    const ok = await session.refreshSession();
    if (!ok) {
      return { name: "home", query: { login: "required" } };
    }
  }

  const perm = to.meta.perm;
  if (typeof perm === "string" && !session.hasPermission(perm)) {
    return { name: "forbidden", query: { perm } };
  }
  return true;
});