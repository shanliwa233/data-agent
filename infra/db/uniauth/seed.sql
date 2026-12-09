-- 认证库开发种子：1 个超管、2 个角色、1 个应用 insightql_web、11 个权限点。
-- 仅在 local / dev 环境执行（make seed）；密码与 client_secret 均为开发默认值，生产不得使用。
-- 可重复执行：全部 ON CONFLICT DO NOTHING。

BEGIN;

INSERT INTO uniauth.app (code, name, client_id, client_secret_hash, redirect_uris, scopes, token_ttl, status)
VALUES (
  'text2sql',
  'InsightQL 问数平台',
  'insightql_web',
  '$2b$10$cJg6Ef7aBvFyE4yvKS8IB.wuetHAL6HGzzESICq1Ft6RcvkV6I.Sq',
  ARRAY['http://localhost:8080/oauth/callback', 'http://localhost:8088/oauth/callback'],
  ARRAY['openid', 'profile', 'text2sql.read'],
  1800,
  1
)
ON CONFLICT (code) DO NOTHING;

INSERT INTO uniauth.app_permission (app_id, code, name, description)
SELECT app.id, seed.code, seed.name, seed.description
FROM uniauth.app app
JOIN (
  VALUES
    ('text2sql:chat:ask', '发起问数', '在工作台发起一次自然语言问数'),
    ('text2sql:sql:view', '查看生成 SQL', '查看生成的 SQL 与 Guard 结果'),
    ('text2sql:query:export', '导出查询结果', '把查询结果导出为文件'),
    ('text2sql:query:cancel', '取消查询', '取消进行中的查询'),
    ('text2sql:datasource:manage', '管理数据源', '新建、同步、停用数据源'),
    ('text2sql:semantic:edit', '编辑语义模型', '编辑指标、术语与关联路径'),
    ('text2sql:semantic:publish', '发布语义模型', '发布语义模型版本'),
    ('text2sql:knowledge:manage', '管理术语与样例', '维护术语、同义词与 Few-shot 样例'),
    ('text2sql:eval:run', '运行评测', '发起评测批次并查看报告'),
    ('text2sql:audit:read', '查看审计', '查看审计事件与对账结果'),
    ('text2sql:admin', '平台管理员', '平台级配置与成员权限入口')
) AS seed(code, name, description) ON TRUE
WHERE app.code = 'text2sql'
ON CONFLICT (app_id, code) DO NOTHING;

INSERT INTO uniauth.org (parent_id, code, name, path, level, sort, status)
VALUES (NULL, 'DQ', '数据智能部', '/1/', 1, 0, 1)
ON CONFLICT (code) DO NOTHING;

INSERT INTO uniauth.role (code, name, parent_id, scope, status)
VALUES ('admin', '平台管理员', NULL, 'global', 1)
ON CONFLICT (code) DO NOTHING;

INSERT INTO uniauth.role (code, name, parent_id, scope, status)
VALUES ('analyst', '数据分析师', NULL, 'global', 1)
ON CONFLICT (code) DO NOTHING;

INSERT INTO uniauth.role_permission (role_id, permission_id)
SELECT role.id, permission.id
FROM uniauth.role role
JOIN uniauth.app_permission permission
  ON permission.app_id = (SELECT id FROM uniauth.app WHERE code = 'text2sql')
WHERE role.code = 'admin'
ON CONFLICT DO NOTHING;

INSERT INTO uniauth.role_permission (role_id, permission_id)
SELECT role.id, permission.id
FROM uniauth.role role
JOIN uniauth.app_permission permission ON TRUE
WHERE role.code = 'analyst'
  AND permission.app_id = (SELECT id FROM uniauth.app WHERE code = 'text2sql')
  AND permission.code IN (
    'text2sql:chat:ask', 'text2sql:sql:view', 'text2sql:query:export', 'text2sql:query:cancel'
  )
ON CONFLICT DO NOTHING;

INSERT INTO uniauth."user" (sub, username, display_name, email, employee_no, status, mfa_enabled)
VALUES ('sub_10001', 'admin', '王管理员', 'admin@text2sql.local', 'E10001', 1, false)
ON CONFLICT (sub) DO NOTHING;

INSERT INTO uniauth.credential (user_id, password_hash)
SELECT user_row.id, '$2b$10$4TQgJ0a837q683SUprSdSufgqyfJGz3DBUMRLSResAlo.cA/qa9Hm'
FROM uniauth."user" user_row
WHERE user_row.sub = 'sub_10001'
ON CONFLICT (user_id) DO NOTHING;

INSERT INTO uniauth.user_org (user_id, org_id, is_primary)
SELECT user_row.id, org.id, true
FROM uniauth."user" user_row
JOIN uniauth.org org ON org.code = 'DQ'
WHERE user_row.sub = 'sub_10001'
ON CONFLICT DO NOTHING;

INSERT INTO uniauth.user_role (user_id, role_id, org_id, granted_by)
SELECT user_row.id, role.id, org.id, 'seed'
FROM uniauth."user" user_row
JOIN uniauth.role role ON role.code = 'admin'
JOIN uniauth.org org ON org.code = 'DQ'
WHERE user_row.sub = 'sub_10001'
ON CONFLICT DO NOTHING;

COMMIT;

-- ── W2：分析师账号 + 行级权限策略（幂等，按 name / sub 判重）──────────────────
BEGIN;

INSERT INTO uniauth."user" (sub, username, display_name, email, employee_no, status, mfa_enabled)
VALUES ('sub_10002', 'analyst01', '李分析', 'analyst01@text2sql.local', 'E10002', 1, false)
ON CONFLICT (sub) DO NOTHING;

INSERT INTO uniauth.credential (user_id, password_hash)
SELECT user_row.id, '$2b$10$4TQgJ0a837q683SUprSdSufgqyfJGz3DBUMRLSResAlo.cA/qa9Hm'
FROM uniauth."user" user_row
WHERE user_row.sub = 'sub_10002'
ON CONFLICT (user_id) DO NOTHING;

INSERT INTO uniauth.user_org (user_id, org_id, is_primary)
SELECT user_row.id, org.id, true
FROM uniauth."user" user_row
JOIN uniauth.org org ON org.code = 'DQ'
WHERE user_row.sub = 'sub_10002'
ON CONFLICT DO NOTHING;

INSERT INTO uniauth.user_role (user_id, role_id, org_id, granted_by)
SELECT user_row.id, role.id, org.id, 'seed'
FROM uniauth."user" user_row
JOIN uniauth.role role ON role.code = 'analyst'
JOIN uniauth.org org ON org.code = 'DQ'
WHERE user_row.sub = 'sub_10002'
ON CONFLICT DO NOTHING;

-- 分析师：直播电商数仓全部表可见，但只允许华东大区数据；昵称脱敏为 name
INSERT INTO uniauth.policy (name, subject_type, subject_id, resource, effect, condition, mask_columns, priority, status)
SELECT '分析师-华东只读', 'role', 'analyst', 'live_dw.*', 'allow', 'region IN (''华东'')', '{"nickname":"name"}'::jsonb, 100, 1
WHERE NOT EXISTS (SELECT 1 FROM uniauth.policy WHERE name = '分析师-华东只读');

-- 分析师：城市等级列不对外开放
INSERT INTO uniauth.policy (name, subject_type, subject_id, resource, effect, condition, mask_columns, priority, status)
SELECT '分析师-城市等级禁见', 'role', 'analyst', 'live_dw.dim_user.city_level', 'deny', NULL, NULL, 200, 1
WHERE NOT EXISTS (SELECT 1 FROM uniauth.policy WHERE name = '分析师-城市等级禁见');

-- 管理员：全部数据，不做行级限制，仅手机号脱敏
INSERT INTO uniauth.policy (name, subject_type, subject_id, resource, effect, condition, mask_columns, priority, status)
SELECT '管理员-全量', 'role', 'admin', 'live_dw.*', 'allow', NULL, '{"phone":"phone"}'::jsonb, 100, 1
WHERE NOT EXISTS (SELECT 1 FROM uniauth.policy WHERE name = '管理员-全量');

COMMIT;
