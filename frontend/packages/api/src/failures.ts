/**
 * 用户可见的错误文案：任何一层抛出的异常，在进界面前都必须被翻译成
 * 「发生了什么 / 为什么 / 下一步做什么」，不允许把 `Failed to fetch`、
 * 错误码、堆栈这类内部信息直接甩给用户。
 *
 * 三类输入：
 * - `ApiError`：后端业务错，`code` 决定标题，后端 `message` 是中文且可读就沿用；
 * - `TypeError`：`fetch` 网络失败（Chrome 的 "Failed to fetch"），统一归为网络错误；
 * - 其它异常：兜底，不读取 `message`，避免浏览器原文漏到界面。
 *
 * 这里是三个前端（控制台 / 管理台 / 小程序）唯一的一份错误文案来源，
 * 页面组件只消费 `Failure`，不再各自读 `cause.message`。
 */

/** 一次失败的展示模型；`code` 只用于排查与埋点，不作为主标题。 */
export interface Failure {
  /** 业务码或客户端标识（NETWORK_ERROR / CANCELLED / UNKNOWN）。 */
  code: string;
  /** 发生了什么，一句话，中文。 */
  title: string;
  /** 具体原因，中文；尽量沿用后端给的可读说明。 */
  message: string;
  /** 下一步怎么做，一句话，中文。 */
  hint: string;
  /** 后端追踪号；反馈问题时提供这串编号，可直接定位一次请求。 */
  traceId: string | null;
  /** 是否值得原地重试。权限类失败重试无意义，只能去申请。 */
  retryable: boolean;
}

interface Copy {
  title: string;
  message: string;
  hint: string;
  retryable: boolean;
}

const FALLBACK: Copy = {
  title: "请求没有完成",
  message: "页面遇到了未预期的错误。",
  hint: "重试一次；仍然失败就把追踪号发给管理员。",
  retryable: true,
};

const COPY: Record<string, Copy> = {
  AUTH_REQUIRED: {
    title: "登录已过期",
    message: "这次请求没有携带有效的登录状态。",
    hint: "重新登录后再提问，输入框里的问题会保留。",
    retryable: false,
  },
  AUTHZ_DENIED: {
    title: "没有这次查询的数据权限",
    message: "当前账号的数据范围不包括这次查询涉及的数据。",
    hint: "点「申请权限」说明业务用途，管理员审批通过后重新提问即可生效。",
    retryable: false,
  },
  QUERY_NOT_FOUND: {
    title: "这条查询记录已经不存在",
    message: "记录可能超过了保留期，或已被清理。",
    hint: "按原问题重新提问会重新生成 SQL 与结果。",
    retryable: true,
  },
  SQL_REJECTED: {
    title: "生成的 SQL 没有通过安全校验",
    message: "常见原因是缺少时间范围、预估扫描行数过大，或查询结构不合规。",
    hint: "补充时间范围（例如「近 7 天」）或缩小查询范围后重试。",
    retryable: true,
  },
  INVALID_ARGUMENT: {
    title: "这次提问的信息不完整",
    message: "缺少必要的参数，或取值不在允许范围内。",
    hint: "补充时间范围、指标口径后重试。",
    retryable: true,
  },
  SEMANTIC_VERSION_CONFLICT: {
    title: "语义模型刚被更新过",
    message: "页面上的口径版本已经落后，继续提交会覆盖他人的修改。",
    hint: "刷新页面拿到最新版本后再操作。",
    retryable: true,
  },
  RATE_LIMITED: {
    title: "提问太频繁了",
    message: "短时间内提交的请求数超过了限额。",
    hint: "等几秒再试，连续提问可以稍作停顿。",
    retryable: true,
  },
  UPSTREAM_UNAVAILABLE: {
    title: "模型或数据源暂时不可用",
    message: "上游没有正常返回，这次查询没有生成结果。",
    hint: "稍后重试；如果连续失败，把追踪号发给管理员。",
    retryable: true,
  },
  MODEL_TOKEN_EXHAUSTED: {
    title: "模型没来得及给出 SQL",
    message: "这次问题的推理长度超过了模型单次输出上限。",
    hint: "把问题拆小（例如先问区间汇总，再问同比）后重试。",
    retryable: true,
  },
  DATA_WINDOW_EMPTY: {
    title: "这段时间数仓里没有数据",
    message: "问题里的时间不在数仓覆盖区间内。",
    hint: "看提示里给出的覆盖起止日期，把时间改到区间内再问。",
    retryable: true,
  },
  DATA_WINDOW_NO_BASELINE: {
    title: "没有去年同期数据，同比算不出来",
    message: "同比要有上一年同期的基数，这段历史数仓里没有。",
    hint: "改问环比，或去掉「同比」只看看当期数字。",
    retryable: true,
  },
  INTERNAL_ERROR: {
    title: "服务处理这次请求时出错了",
    message: "服务端发生了未预期的异常。",
    hint: "重试一次；仍然失败就把追踪号发给管理员。",
    retryable: true,
  },
  NETWORK_ERROR: {
    title: "连不上服务",
    message: "网络中断，或服务正在重启，请求没有到达服务器。",
    hint: "检查网络后重试；本地开发请确认后端已启动。",
    retryable: true,
  },
  CANCELLED: {
    title: "已取消这次提问",
    message: "请求被新的提问替换，或页面已经离开。",
    hint: "需要结果就重新提问一次。",
    retryable: false,
  },
};

/** 后端 message 里常见的开发向措辞，翻成用户能懂的说法。 */
const MESSAGE_REWRITE: ReadonlyArray<readonly [RegExp, string]> = [
  [/模型返回为空/, "模型这次没有返回可用的 SQL，问题可能太复杂。"],
  [/模型服务返回异常/, "模型服务返回了异常状态。"],
  [/数据源执行失败/, "数据源执行 SQL 时出错，可能是字段与当前查询对不上。"],
  [/查询预检未通过/, "查询没通过执行前的预检，通常是条件写得太宽。"],
  [/预估扫描行数过大/, "这条查询要扫描的数据量太大，被拦在预检。"],
  [/召回上下文缺失/, "这次提问没能匹配到可用的表与指标。"],
];

const CJK = /[\u4e00-\u9fff]/;

/** 判断后端 message 是否适合直接展示：必须含中文，且不是浏览器/驱动原文。 */
function isReadableMessage(message: string): boolean {
  const text = message.trim();
  if (!text || !CJK.test(text)) {
    return false;
  }
  return !/failed to fetch|networkerror|load failed|econnrefused|timeout|aborted|undefined/i.test(
    text,
  );
}

function humanize(message: string): string | null {
  const text = message.trim();
  if (!isReadableMessage(text)) {
    return null;
  }
  for (const [pattern, replacement] of MESSAGE_REWRITE) {
    if (pattern.test(text)) {
      return replacement;
    }
  }
  return text;
}

function copyOf(code: string): { code: string; copy: Copy } {
  const copy = COPY[code];
  return copy ? { code, copy } : { code: "UNKNOWN", copy: FALLBACK };
}

function build(code: string, copy: Copy, message: string, traceId: string | null): Failure {
  return {
    code,
    title: copy.title,
    message,
    hint: copy.hint,
    traceId: traceId && traceId.trim() ? traceId.trim() : null,
    retryable: copy.retryable,
  };
}

/** 后端业务错（含 SSE `error` 帧）统一入口。 */
export function serverFailure(
  code: string,
  message = "",
  traceId: string | null = null,
): Failure {
  const picked = copyOf(code);
  return build(picked.code, picked.copy, humanize(message) ?? picked.copy.message, traceId);
}

/** 浏览器把请求取消（切换提问、离开页面）时的异常，不算失败。 */
export function isAbortError(cause: unknown): boolean {
  if (cause instanceof DOMException) {
    return cause.name === "AbortError";
  }
  return (
    typeof cause === "object" &&
    cause !== null &&
    "name" in cause &&
    (cause as { name?: unknown }).name === "AbortError"
  );
}

/** `fetch` 在断网、跨域被拦、服务未启动时抛 `TypeError("Failed to fetch")`。 */
export function isNetworkError(cause: unknown): boolean {
  return cause instanceof TypeError;
}

/** 任意异常 → 可直接渲染的失败视图；页面不要自己读 `cause.message`。 */
export function describeFailure(cause: unknown): Failure {
  if (cause instanceof ApiError) {
    return withDetails(serverFailure(cause.code, cause.message, cause.traceId), cause.details);
  }
  const coded = asCodedError(cause);
  if (coded) {
    return withDetails(serverFailure(coded.code, coded.message, coded.traceId), coded.details);
  }
  if (isAbortError(cause)) {
    const picked = copyOf("CANCELLED");
    return build(picked.code, picked.copy, picked.copy.message, null);
  }
  if (isNetworkError(cause)) {
    const picked = copyOf("NETWORK_ERROR");
    return build(picked.code, picked.copy, picked.copy.message, null);
  }
  return build("UNKNOWN", FALLBACK, FALLBACK.message, null);
}

interface CodedError {
  code: string;
  message: string;
  traceId: string | null;
  details: Record<string, unknown>;
}

/**
 * 小程序等端用自己的 `HttpError`，不是这里的 `ApiError`；
 * 只要它带标准业务码（全大写 + 下划线）就按业务错处理，文案仍然统一。
 */
function asCodedError(cause: unknown): CodedError | null {
  if (typeof cause !== "object" || cause === null) {
    return null;
  }
  const record = cause as Record<string, unknown>;
  const code = record["code"];
  if (typeof code !== "string" || !/^[A-Z][A-Z0-9_]+$/.test(code)) {
    return null;
  }
  const message = typeof record["message"] === "string" ? record["message"] : "";
  const traceId = typeof record["traceId"] === "string" ? record["traceId"] : null;
  const details =
    typeof record["details"] === "object" && record["details"] !== null
      ? (record["details"] as Record<string, unknown>)
      : {};
  return { code, message, traceId, details };
}

/**
 * 表单类接口把逐条校验结果放在 `details.errors`（数组）里；
 * 这种情况比 `message` 更具体，优先展示，仍然过一遍可读性过滤。
 */
function withDetails(failure: Failure, details: Record<string, unknown>): Failure {
  const errors = details["errors"];
  if (!Array.isArray(errors) || errors.length === 0) {
    return failure;
  }
  const readable = errors
    .map((item) => String(item).trim())
    .filter((item) => isReadableMessage(item));
  if (readable.length === 0) {
    return failure;
  }
  return { ...failure, message: readable.join("；") };
}

/** 只有一行文案的场景（toast、表单下方的提示）用这个，保证不会漏出英文。 */
export function describeFailureText(cause: unknown): string {
  const failure = describeFailure(cause);
  return `${failure.title}：${failure.message}`;
}

/** 后端业务错：携带 `code` / `message` / `details` / `trace_id`。 */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  /** 后端追踪号：响应体里的 `trace_id`，排查时用它定位一次请求。 */
  readonly traceId: string | null;
  /** 后端 details：403 里带 policy_hash / permission，前端据此展示「申请权限」。 */
  readonly details: Record<string, unknown>;

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> = {},
    traceId: string | null = null,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code || "INTERNAL_ERROR";
    this.details = details;
    this.traceId = traceId && traceId.trim() ? traceId.trim() : null;
  }
}