"""P1-37 契约同步：以运行中的 FastAPI 路由为真相，重建 docs/contracts/openapi.yaml。

- 平台路径：直接取 `app.openapi()`，覆盖 yaml 里的同名路径；
- 认证中心路径（/oauth/*、/webhooks、/api/v1/authz/*、/api/v1/data-scope、/api/v1/audit/events）
  保留人工维护的定义，不自动生成；
- 管理台 20 条：Spring 侧没有 springdoc，按 Controller 映射补最小契约
  （路径、方法、参数、通用对象响应）。

用法：
    cd backend/insightql
    uv run --python 3.12 python ../../scripts/dev/w8-openapi-sync.py
    uv run --python 3.12 python ../../scripts/dev/w8-openapi-sync.py --check
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend" / "insightql"))

from app.core.config import Settings
from app.main import create_app

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "docs" / "contracts" / "openapi.yaml"

AUTH_PREFIXES = ("/oauth/", "/webhooks", "/api/v1/authz/", "/api/v1/data-scope", "/api/v1/audit/events")

ADMIN_ENDPOINTS: list[tuple[str, str, str]] = [
    ("get", "/api/v1/admin/me", "当前登录人、权限点与 CSRF 头名"),
    ("get", "/api/v1/admin/users", "用户分页"),
    ("post", "/api/v1/admin/users", "建用户并绑定主组织与初始角色"),
    ("patch", "/api/v1/admin/users/{id}/status", "停用/启用用户并吊销会话"),
    ("put", "/api/v1/admin/users/{id}/roles", "覆盖式更新用户角色"),
    ("get", "/api/v1/admin/orgs", "组织树"),
    ("post", "/api/v1/admin/orgs", "新建组织"),
    ("patch", "/api/v1/admin/orgs/{id}", "改名/移动/停用组织"),
    ("get", "/api/v1/admin/roles", "角色清单"),
    ("post", "/api/v1/admin/roles", "新建角色并授予权限点"),
    ("patch", "/api/v1/admin/roles/{id}", "修改角色"),
    ("get", "/api/v1/admin/permissions", "权限点清单"),
    ("get", "/api/v1/admin/apps", "应用接入清单"),
    ("get", "/api/v1/admin/policies", "数据权限策略"),
    ("post", "/api/v1/admin/policies/format", "策略格式化"),
    ("post", "/api/v1/admin/policies/simulate", "策略试算"),
    ("get", "/api/v1/admin/policies/conflicts", "策略冲突检测"),
    ("get", "/api/v1/admin/sessions", "在线会话"),
    ("post", "/api/v1/admin/sessions/{id}/revoke", "强制下线单个会话"),
    ("post", "/api/v1/admin/sessions/revoke-all", "强制下线某用户全部会话"),
    ("get", "/api/v1/admin/audit", "审计检索"),
    ("get", "/api/v1/admin/audit/stats", "审计统计"),
]


def _is_auth_path(path: str) -> bool:
    return path == "/healthz" or path.startswith(AUTH_PREFIXES)


def _admin_operation(method: str, path: str, summary: str) -> dict[str, Any]:
    parameters = []
    for part in path.split("/"):
        if part.startswith("{") and part.endswith("}"):
            parameters.append(
                {
                    "name": part[1:-1],
                    "in": "path",
                    "required": True,
                    "schema": {"type": "string"},
                }
            )
    return {
        "tags": ["admin"],
        "summary": summary,
        "description": "管理台与认证中心同源，使用 Spring Session + CSRF，不使用 Bearer Token。",
        "security": [{"sessionCookie": []}],
        "parameters": parameters,
        "responses": {
            "200": {
                "description": "成功",
                "content": {
                    "application/json": {"schema": {"$ref": "#/components/schemas/AdminObject"}}
                },
            },
            "401": {"$ref": "#/components/responses/Unauthorized"},
            "403": {"$ref": "#/components/responses/Forbidden"},
        },
    }


def build() -> dict[str, Any]:
    current = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    app = create_app(Settings(authz_api="http://auth.invalid/api/v1"))
    platform = app.openapi()

    paths: dict[str, Any] = {
        path: spec
        for path, spec in current.get("paths", {}).items()
        if _is_auth_path(path) and not path.startswith("/api/v1/admin")
    }
    for path, spec in platform["paths"].items():
        paths[path] = spec
    for method, path, summary in ADMIN_ENDPOINTS:
        paths.setdefault(path, {})[method] = _admin_operation(method, path, summary)

    components = current.get("components", {})
    for section, items in platform.get("components", {}).items():
        target = components.setdefault(section, {})
        for key, value in items.items():
            target.setdefault(key, value)
    components.setdefault("schemas", {}).setdefault(
        "AdminObject", {"type": "object", "additionalProperties": True}
    )
    components.setdefault("tags", [])
    tags = {item["name"]: item for item in current.get("tags", [])}
    tags.setdefault("admin", {"name": "admin", "description": "认证管理台（Spring Session）"})

    return {
        "openapi": "3.1.0",
        "info": {
            "title": "InsightQL 契约（平台 BFF + 认证中心 + 管理台）",
            "version": "1.0.0-p1",
            "description": (
                "平台 BFF 默认 http://localhost:8080，认证中心默认 http://localhost:8081。"
                "平台路径由 FastAPI 路由自动生成（w8-openapi-sync.py），"
                "认证中心与管理台路径人工维护。"
                "错误响应固定 `{code, message, trace_id, details}`。"
            ),
        },
        "servers": current.get("servers", []),
        "tags": list(tags.values()),
        "paths": dict(sorted(paths.items())),
        "components": components,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="只校验，不写文件")
    args = parser.parse_args()

    document = build()
    rendered = yaml.safe_dump(document, allow_unicode=True, sort_keys=False, width=100)
    if args.check:
        current = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
        yaml_paths = set(current.get("paths", {}))
        missing = sorted(set(document["paths"]) - yaml_paths)
        extra = sorted(yaml_paths - set(document["paths"]))
        same = not missing and not extra
        print(
            f"paths: yaml={len(yaml_paths)} spec={len(document['paths'])} 一致={same}"
        )
        if missing:
            print("yaml 缺失：", ", ".join(missing))
        if extra:
            print("yaml 多余：", ", ".join(extra))
        return 0 if same else 1

    CONTRACT.write_text(rendered, encoding="utf-8")
    print(f"写入 {CONTRACT}：{len(document['paths'])} 条路径")
    print(json.dumps({"paths": len(document["paths"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
