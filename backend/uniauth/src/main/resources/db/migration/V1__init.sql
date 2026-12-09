-- V1 · 认证库 uniauth 初始结构（13 张表）
-- 字段与 COMMENT 严格以 docs/02-功能详细设计.md §12.3.2–12.3.5 为准；改列必须同步改 COMMENT。
-- 注意：user 是 PostgreSQL 保留字，表名 uniauth."user" 必须加引号（文档 §12.3.3 的裸写会报语法错误）。

CREATE SCHEMA IF NOT EXISTS uniauth;

CREATE TABLE uniauth.app (
  id                 bigserial PRIMARY KEY,
  code               varchar(32)  NOT NULL,
  name               varchar(64)  NOT NULL,
  client_id          varchar(64)  NOT NULL,
  client_secret_hash varchar(128) NOT NULL,
  redirect_uris      text[]       NOT NULL DEFAULT '{}',
  scopes             text[]       NOT NULL DEFAULT '{}',
  token_ttl          int          NOT NULL DEFAULT 1800,
  status             smallint     NOT NULL DEFAULT 1,
  created_at         timestamptz  NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_app_code ON uniauth.app (code);
CREATE UNIQUE INDEX ux_app_client ON uniauth.app (client_id);

COMMENT ON TABLE  uniauth.app IS '接入应用：每个业务系统一个 client，对应一套回调与 scope';
COMMENT ON COLUMN uniauth.app.code IS '应用编码，如 text2sql';
COMMENT ON COLUMN uniauth.app.client_id IS 'OAuth client_id';
COMMENT ON COLUMN uniauth.app.client_secret_hash IS 'client_secret 的 bcrypt 哈希，明文只在创建时展示一次';
COMMENT ON COLUMN uniauth.app.redirect_uris IS '允许的回调地址白名单，必须精确匹配';
COMMENT ON COLUMN uniauth.app.scopes IS '允许申请的 scope 列表';
COMMENT ON COLUMN uniauth.app.token_ttl IS 'access_token 有效期秒数，默认 30 分钟';
COMMENT ON COLUMN uniauth.app.status IS '状态：1 启用 / 0 停用';

CREATE TABLE uniauth.app_permission (
  id          bigserial PRIMARY KEY,
  app_id      bigint       NOT NULL REFERENCES uniauth.app (id),
  code        varchar(64)  NOT NULL,
  name        varchar(64)  NOT NULL,
  description varchar(255),
  created_at  timestamptz  NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_app_perm ON uniauth.app_permission (app_id, code);

COMMENT ON TABLE  uniauth.app_permission IS '权限点：由应用注册时上报，认证中心只登记不发明';
COMMENT ON COLUMN uniauth.app_permission.code IS '权限点编码，命名规范 应用:资源:动作，如 text2sql:chat:ask';
COMMENT ON COLUMN uniauth.app_permission.name IS '权限点名称，如 发起问数';
COMMENT ON COLUMN uniauth.app_permission.description IS '权限点说明，用于角色配置页展示';

CREATE TABLE uniauth.org (
  id        bigserial PRIMARY KEY,
  parent_id bigint,
  code      varchar(32)  NOT NULL,
  name      varchar(64)  NOT NULL,
  path      varchar(255) NOT NULL,
  level     smallint     NOT NULL DEFAULT 1,
  sort      int          NOT NULL DEFAULT 0,
  status    smallint     NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX ux_org_code ON uniauth.org (code);
CREATE INDEX ix_org_path ON uniauth.org (path varchar_pattern_ops);

COMMENT ON TABLE  uniauth.org IS '组织架构：树形，行级权限靠 path 前缀匹配授权';
COMMENT ON COLUMN uniauth.org.parent_id IS '父组织 ID，根节点为空';
COMMENT ON COLUMN uniauth.org.code IS '组织编码，与 HR 系统一致';
COMMENT ON COLUMN uniauth.org.name IS '组织名称，如 数据智能部';
COMMENT ON COLUMN uniauth.org.path IS '物化路径，形如 /1/12/58/，用于「含下级」授权';
COMMENT ON COLUMN uniauth.org.level IS '层级，根为 1';
COMMENT ON COLUMN uniauth.org.sort IS '同级排序值';
COMMENT ON COLUMN uniauth.org.status IS '状态：1 正常 / 0 撤销';

CREATE TABLE uniauth."user" (
  id            bigserial PRIMARY KEY,
  sub           varchar(64)  NOT NULL,
  username      varchar(64)  NOT NULL,
  display_name  varchar(64)  NOT NULL,
  email         varchar(128),
  phone_enc     varchar(255),
  employee_no   varchar(32),
  status        smallint     NOT NULL DEFAULT 1,
  mfa_enabled   boolean      NOT NULL DEFAULT false,
  last_login_at timestamptz,
  created_at    timestamptz  NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_user_sub ON uniauth."user" (sub);
CREATE UNIQUE INDEX ux_user_login ON uniauth."user" (username);
CREATE INDEX ix_user_emp ON uniauth."user" (employee_no);

COMMENT ON TABLE  uniauth."user" IS '用户账号：密码哈希在 credential 表，本表只放身份属性';
COMMENT ON COLUMN uniauth."user".sub IS '全局唯一主体 ID，业务系统只认这个值，如 sub_10231';
COMMENT ON COLUMN uniauth."user".username IS '登录名';
COMMENT ON COLUMN uniauth."user".display_name IS '姓名';
COMMENT ON COLUMN uniauth."user".email IS '企业邮箱';
COMMENT ON COLUMN uniauth."user".phone_enc IS '手机号密文（AES-GCM），用于 MFA 与找回';
COMMENT ON COLUMN uniauth."user".employee_no IS '工号，与 HR 对齐';
COMMENT ON COLUMN uniauth."user".status IS '状态：1 在职 / 0 停用（停用立即吊销全部会话）';
COMMENT ON COLUMN uniauth."user".mfa_enabled IS '是否开启 MFA';
COMMENT ON COLUMN uniauth."user".last_login_at IS '最近登录时间';

CREATE TABLE uniauth.credential (
  user_id        bigint      PRIMARY KEY REFERENCES uniauth."user" (id),
  password_hash  varchar(128),
  mfa_secret_enc varchar(255),
  updated_at     timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE  uniauth.credential IS '凭据：与身份属性分表，单独控制读权限';
COMMENT ON COLUMN uniauth.credential.password_hash IS 'bcrypt 哈希；SSO 用户为空';
COMMENT ON COLUMN uniauth.credential.mfa_secret_enc IS 'TOTP 密钥密文';
COMMENT ON COLUMN uniauth.credential.updated_at IS '上次改密时间';

CREATE TABLE uniauth.user_org (
  user_id    bigint   NOT NULL REFERENCES uniauth."user" (id),
  org_id     bigint   NOT NULL REFERENCES uniauth.org (id),
  is_primary boolean  NOT NULL DEFAULT false,
  PRIMARY KEY (user_id, org_id)
);

COMMENT ON TABLE  uniauth.user_org IS '用户与组织：允许一人多部门，主部门只有一个';
COMMENT ON COLUMN uniauth.user_org.is_primary IS '是否主部门，决定默认数据范围';

CREATE TABLE uniauth.role (
  id        bigserial PRIMARY KEY,
  code      varchar(32)  NOT NULL,
  name      varchar(64)  NOT NULL,
  parent_id bigint,
  scope     varchar(16)  NOT NULL DEFAULT 'global',
  status    smallint     NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX ux_role_code ON uniauth.role (code);

COMMENT ON TABLE  uniauth.role IS '角色：继承式的权限集合，上级角色自动获得下级全部权限点';
COMMENT ON COLUMN uniauth.role.code IS '角色编码，如 analyst、modeler、admin';
COMMENT ON COLUMN uniauth.role.name IS '角色名称';
COMMENT ON COLUMN uniauth.role.parent_id IS '父角色 ID，用于继承';
COMMENT ON COLUMN uniauth.role.scope IS '作用域：global 全公司 / org 仅本组织';
COMMENT ON COLUMN uniauth.role.status IS '状态：1 启用 / 0 停用';

CREATE TABLE uniauth.role_permission (
  role_id       bigint NOT NULL REFERENCES uniauth.role (id),
  permission_id bigint NOT NULL REFERENCES uniauth.app_permission (id),
  PRIMARY KEY (role_id, permission_id)
);

COMMENT ON TABLE  uniauth.role_permission IS '角色与权限点：决定菜单、按钮可见性的唯一来源';

CREATE TABLE uniauth.user_role (
  user_id    bigint      NOT NULL REFERENCES uniauth."user" (id),
  role_id    bigint      NOT NULL REFERENCES uniauth.role (id),
  org_id     bigint      NOT NULL REFERENCES uniauth.org (id),
  granted_by varchar(64) NOT NULL,
  granted_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, role_id, org_id)
);
CREATE INDEX ix_user_role_user ON uniauth.user_role (user_id);

COMMENT ON TABLE  uniauth.user_role IS '用户角色：带组织范围，同一人在不同部门可有不同角色';
COMMENT ON COLUMN uniauth.user_role.org_id IS '授权范围所在组织，数据权限以此组织的 path 为起点';
COMMENT ON COLUMN uniauth.user_role.granted_by IS '授予人主体 ID';
COMMENT ON COLUMN uniauth.user_role.granted_at IS '授予时间';

CREATE TABLE uniauth.policy (
  id           bigserial PRIMARY KEY,
  name         varchar(64)  NOT NULL,
  subject_type varchar(16)  NOT NULL,
  subject_id   varchar(64)  NOT NULL,
  resource     varchar(128) NOT NULL,
  effect       varchar(8)   NOT NULL DEFAULT 'allow',
  condition    text,
  mask_columns jsonb,
  priority     int          NOT NULL DEFAULT 100,
  status       smallint     NOT NULL DEFAULT 1,
  updated_at   timestamptz  NOT NULL DEFAULT now()
);
CREATE INDEX ix_policy_subject ON uniauth.policy (subject_type, subject_id);
CREATE INDEX ix_policy_resource ON uniauth.policy (resource);

COMMENT ON TABLE  uniauth.policy IS '数据权限策略：ABAC 表达式，决定可见表、行级条件与列脱敏';
COMMENT ON COLUMN uniauth.policy.name IS '策略名称，如 华东区订单可见';
COMMENT ON COLUMN uniauth.policy.subject_type IS '主体类型：role / user / org';
COMMENT ON COLUMN uniauth.policy.subject_id IS '主体标识：角色编码、主体 ID 或组织编码';
COMMENT ON COLUMN uniauth.policy.resource IS '资源：数据源.表 或 数据源.*';
COMMENT ON COLUMN uniauth.policy.effect IS '效果：allow 允许 / deny 显式拒绝（deny 优先）';
COMMENT ON COLUMN uniauth.policy.condition IS $$行级条件表达式，如 region IN ('华东','华东一区') AND dt >= '${today-30}'$$;
COMMENT ON COLUMN uniauth.policy.mask_columns IS '列脱敏配置，如 {"user_phone":"phone"}';
COMMENT ON COLUMN uniauth.policy.priority IS '优先级，数值大者先合并；同优先级出现冲突则告警';
COMMENT ON COLUMN uniauth.policy.status IS '状态：1 生效 / 0 停用';

CREATE TABLE uniauth.session (
  id                 varchar(32) PRIMARY KEY,
  user_id            bigint      NOT NULL REFERENCES uniauth."user" (id),
  app_id             bigint      NOT NULL REFERENCES uniauth.app (id),
  device             varchar(32),
  ip                 inet,
  ua                 varchar(255),
  refresh_token_hash varchar(128) NOT NULL,
  issued_at          timestamptz NOT NULL DEFAULT now(),
  expires_at         timestamptz NOT NULL,
  revoked_at         timestamptz
);
CREATE INDEX ix_session_user ON uniauth.session (user_id, issued_at DESC);

COMMENT ON TABLE  uniauth.session IS '会话：一次登录一行，支持强制下线';
COMMENT ON COLUMN uniauth.session.id IS '会话 ID，写进 access_token 的 sid 声明';
COMMENT ON COLUMN uniauth.session.device IS '设备类型：web / ios / android / mp 小程序';
COMMENT ON COLUMN uniauth.session.ip IS '登录 IP';
COMMENT ON COLUMN uniauth.session.ua IS 'User-Agent';
COMMENT ON COLUMN uniauth.session.refresh_token_hash IS 'refresh_token 哈希，不存明文';
COMMENT ON COLUMN uniauth.session.expires_at IS '刷新令牌过期时间';
COMMENT ON COLUMN uniauth.session.revoked_at IS '吊销时间，非空即已失效（强制下线只改这一列）';

CREATE TABLE uniauth.audit_event (
  id          bigserial,
  ts          timestamptz  NOT NULL DEFAULT now(),
  subject     varchar(64),
  app         varchar(32),
  event       varchar(48)  NOT NULL,
  object      varchar(128),
  result      varchar(8)   NOT NULL,
  reason      varchar(64),
  ip          inet,
  ua          varchar(255),
  trace_id    varchar(32),
  policy_hash varchar(16),
  prev_hash   varchar(64),
  hash        varchar(64)  NOT NULL
) PARTITION BY RANGE (ts);

CREATE TABLE uniauth.audit_event_2026_12 PARTITION OF uniauth.audit_event
  FOR VALUES FROM ('2026-12-01') TO ('2027-01-01');

COMMENT ON TABLE  uniauth.audit_event IS '审计事件：只追加、按哈希链串联、按月分区，保留 180 天';
COMMENT ON COLUMN uniauth.audit_event.ts IS '事件时间，分区键';
COMMENT ON COLUMN uniauth.audit_event.subject IS '操作主体：主体 ID 或 system';
COMMENT ON COLUMN uniauth.audit_event.app IS '所属应用：uniauth / text2sql / 其他接入方';
COMMENT ON COLUMN uniauth.audit_event.event IS '事件类型，如 login.success、data.query、prompt.publish';
COMMENT ON COLUMN uniauth.audit_event.object IS '操作对象，如 datasource:doris_sales、user:sub_10231';
COMMENT ON COLUMN uniauth.audit_event.result IS '结果：success / deny / fail';
COMMENT ON COLUMN uniauth.audit_event.reason IS '原因码，失败时必有';
COMMENT ON COLUMN uniauth.audit_event.ip IS '来源 IP';
COMMENT ON COLUMN uniauth.audit_event.trace_id IS '链路 ID，可与 Tempo / Langfuse 关联（注意不要做 Loki label）';
COMMENT ON COLUMN uniauth.audit_event.policy_hash IS '本次授权所用策略版本指纹';
COMMENT ON COLUMN uniauth.audit_event.prev_hash IS '前一条事件的哈希，形成链';
COMMENT ON COLUMN uniauth.audit_event.hash IS '本条事件内容 + prev_hash 的 SHA-256，用于篡改检测';

CREATE TABLE uniauth.audit_outbox (
  id         bigserial PRIMARY KEY,
  event_id   bigint      NOT NULL,
  payload    jsonb       NOT NULL,
  status     varchar(16) NOT NULL DEFAULT 'pending',
  retry      smallint    NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now(),
  relayed_at timestamptz
);
CREATE INDEX ix_outbox_pending ON uniauth.audit_outbox (created_at) WHERE status = 'pending';

COMMENT ON TABLE  uniauth.audit_outbox IS '审计 outbox：PG 事务内落库，relay 进程异步推到 ClickHouse 分析副本';
COMMENT ON COLUMN uniauth.audit_outbox.event_id IS '对应的 audit_event.id';
COMMENT ON COLUMN uniauth.audit_outbox.payload IS '推送载荷，含分区字段与分析副本所需列';
COMMENT ON COLUMN uniauth.audit_outbox.status IS '状态：pending / sent / dead';
COMMENT ON COLUMN uniauth.audit_outbox.retry IS '已重试次数，超过 5 次转 dead 并告警';
COMMENT ON COLUMN uniauth.audit_outbox.relayed_at IS '中继完成时间';
