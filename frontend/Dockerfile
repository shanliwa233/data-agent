# 控制台前端（Vue 3.5 + Vite 7），构建上下文：frontend
# 产物由 nginx 托管，/api 与 /oauth 反代到 insightql 容器，/auth 反代到 uniauth 容器。

FROM node:22-slim AS build

WORKDIR /web

RUN corepack enable && corepack prepare pnpm@10.9.0 --activate

COPY pnpm-workspace.yaml pnpm-lock.yaml package.json ./
COPY packages/api/package.json packages/api/
COPY packages/auth/package.json packages/auth/
COPY packages/charts/package.json packages/charts/
COPY packages/ui/package.json packages/ui/
COPY apps/console/package.json apps/console/

RUN pnpm install --frozen-lockfile

COPY . .

# 相对路径请求，交由网关反代，不在前端写死后端地址
ARG VITE_API_BASE=
ENV VITE_API_BASE=${VITE_API_BASE}

RUN pnpm --filter @insightql/console build

FROM nginx:1.28-alpine

COPY --from=build /web/apps/console/dist /usr/share/nginx/html
COPY nginx.console.conf /etc/nginx/conf.d/default.conf

EXPOSE 80

HEALTHCHECK --interval=10s --timeout=3s --retries=10 \
    CMD ["wget", "-qO-", "http://127.0.0.1/healthz", ">/dev/null", "2>&1"]
