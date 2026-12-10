import { createRouter, createWebHistory } from "vue-router";
import type { RouteRecordRaw } from "vue-router";

import { PERMISSIONS, useSessionStore } from "@insightql/auth";

import ConsoleLayout from "./layout/ConsoleLayout.vue";

declare module "vue-router" {
  interface RouteMeta {
    title?: string;
    /** 页面级权限点；为空表示登录即可访问。 */
    perm?: string;
    /** 是否出现在侧栏菜单（菜单由路由表生成，不手写第二份）。 */
    nav?: boolean;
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
        meta: { title: "问数", nav: true, perm: PERMISSIONS.chatAsk },
      },
      {
        path: "history",
        name: "history",
        component: () => import("./views/HistoryView.vue"),
        meta: { title: "历史记录", nav: true, perm: PERMISSIONS.chatAsk },
      },
      {
        path: "dashboard",
        name: "dashboard",
        component: () => import("./views/DashboardView.vue"),
        meta: { title: "工作台", nav: true },
      },
      {
        path: "boards",
        name: "boards",
        component: () => import("./views/DashboardBoardView.vue"),
        meta: { title: "看板订阅", nav: true, perm: PERMISSIONS.chatAsk },
      },
      {
        path: "semantic",
        name: "semantic",
        component: () => import("./views/SemanticView.vue"),
        meta: { title: "语义模型", nav: true, perm: PERMISSIONS.semanticEdit },
      },
      {
        path: "knowledge",
        name: "knowledge",
        component: () => import("./views/KnowledgeView.vue"),
        meta: { title: "知识库", nav: true, perm: PERMISSIONS.knowledgeManage },
      },
      {
        path: "prompts",
        name: "prompts",
        component: () => import("./views/PromptsView.vue"),
        meta: { title: "提示词", nav: true, perm: PERMISSIONS.semanticEdit },
      },
      {
        path: "models",
        name: "models",
        component: () => import("./views/ModelsView.vue"),
        meta: { title: "模型配置", nav: true, perm: PERMISSIONS.semanticEdit },
      },
      {
        path: "eval",
        name: "eval",
        component: () => import("./views/EvalView.vue"),
        meta: { title: "评测中心", nav: true, perm: PERMISSIONS.evalRun },
      },
      {
        path: "badcases",
        name: "badcases",
        component: () => import("./views/BadcaseView.vue"),
        meta: { title: "待办池", nav: true, perm: PERMISSIONS.evalRun },
      },
      {
        path: "gate",
        name: "gate",
        component: () => import("./views/GateView.vue"),
        meta: { title: "门禁与灰度", nav: true, perm: PERMISSIONS.semanticPublish },
      },
      {
        path: "datasources",
        name: "datasources",
        component: () => import("./views/DatasourcesView.vue"),
        meta: {
          title: "数据源",
          nav: true,
          perm: PERMISSIONS.datasourceManage,
        },
      },
      {
        path: "datasources/:id(\\d+)/tables",
        name: "datasource-tables",
        component: () => import("./views/DatasourceTablesView.vue"),
        meta: {
          title: "表与字段",
          perm: PERMISSIONS.datasourceManage,
        },
      },
      {
        path: "observability",
        name: "observability",
        component: () => import("./views/ObservabilityView.vue"),
        meta: { title: "观测", nav: true, perm: PERMISSIONS.auditRead },
      },
      {
        path: "tracing",
        name: "tracing",
        component: () => import("./views/TracingView.vue"),
        meta: { title: "链路", nav: true, perm: PERMISSIONS.auditRead },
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