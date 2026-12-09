"""11 个权限点常量：与认证中心 app_permission 注册值一一对应，业务代码只允许引用这里。"""

from typing import Final

PERMISSION_CHAT_ASK: Final = "text2sql:chat:ask"
PERMISSION_SQL_VIEW: Final = "text2sql:sql:view"
PERMISSION_QUERY_EXPORT: Final = "text2sql:query:export"
PERMISSION_QUERY_CANCEL: Final = "text2sql:query:cancel"
PERMISSION_DATASOURCE_MANAGE: Final = "text2sql:datasource:manage"
PERMISSION_SEMANTIC_EDIT: Final = "text2sql:semantic:edit"
PERMISSION_SEMANTIC_PUBLISH: Final = "text2sql:semantic:publish"
PERMISSION_KNOWLEDGE_MANAGE: Final = "text2sql:knowledge:manage"
PERMISSION_EVAL_RUN: Final = "text2sql:eval:run"
PERMISSION_AUDIT_READ: Final = "text2sql:audit:read"
PERMISSION_ADMIN: Final = "text2sql:admin"

ALL_PERMISSIONS: Final[tuple[str, ...]] = (
    PERMISSION_CHAT_ASK,
    PERMISSION_SQL_VIEW,
    PERMISSION_QUERY_EXPORT,
    PERMISSION_QUERY_CANCEL,
    PERMISSION_DATASOURCE_MANAGE,
    PERMISSION_SEMANTIC_EDIT,
    PERMISSION_SEMANTIC_PUBLISH,
    PERMISSION_KNOWLEDGE_MANAGE,
    PERMISSION_EVAL_RUN,
    PERMISSION_AUDIT_READ,
    PERMISSION_ADMIN,
)
