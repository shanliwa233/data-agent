import { describe, expect, it } from "vitest";

import { ApiError, describeFailure, describeFailureText, isAbortError, serverFailure } from "./failures";

describe("错误文案归一化", () => {
  it("业务码给中文标题，错误码只作为角标", () => {
    const failure = serverFailure("QUERY_NOT_FOUND");
    expect(failure.title).toBe("这条查询记录已经不存在");
    expect(failure.code).toBe("QUERY_NOT_FOUND");
    expect(failure.retryable).toBe(true);
  });

  it("权限失败不可重试", () => {
    expect(serverFailure("AUTHZ_DENIED").retryable).toBe(false);
  });

  it("后端中文说明优先于默认文案", () => {
    const failure = serverFailure("INVALID_ARGUMENT", "问题里没有给出时间范围");
    expect(failure.message).toBe("问题里没有给出时间范围");
  });

  it("开发向措辞翻成人话", () => {
    expect(serverFailure("UPSTREAM_UNAVAILABLE", "模型返回为空").message).toContain(
      "没有返回可用的 SQL",
    );
  });

  it("未知业务码落兜底，不外泄英文", () => {
    const failure = serverFailure("SOMETHING_NEW", "Failed to fetch");
    expect(failure.title).toBe("请求没有完成");
    expect(failure.message).not.toMatch(/fetch/i);
  });

  it("网络异常统一成网络错误", () => {
    const failure = describeFailure(new TypeError("Failed to fetch"));
    expect(failure.code).toBe("NETWORK_ERROR");
    expect(failure.title).toBe("连不上服务");
    expect(describeFailureText(new TypeError("Failed to fetch"))).not.toMatch(/fetch/i);
  });

  it("请求取消不算失败", () => {
    const abort = new DOMException("aborted", "AbortError");
    expect(isAbortError(abort)).toBe(true);
    expect(describeFailure(abort).code).toBe("CANCELLED");
    expect(describeFailure(abort).retryable).toBe(false);
  });

  it("ApiError 带出追踪号", () => {
    const error = new ApiError(503, "UPSTREAM_UNAVAILABLE", "模型返回为空", {}, "abc123");
    const failure = describeFailure(error);
    expect(failure.traceId).toBe("abc123");
    expect(failure.code).toBe("UPSTREAM_UNAVAILABLE");
  });

  it("小程序这类自带业务码的异常同样走统一文案", () => {
    const miniError = { name: "HttpError", code: "DATA_WINDOW_EMPTY", message: "", traceId: "t1" };
    const failure = describeFailure(miniError);
    expect(failure.code).toBe("DATA_WINDOW_EMPTY");
    expect(failure.title).toContain("没有数据");
    expect(failure.traceId).toBe("t1");
  });

  it("数仓没有这段时间数据时，把区间原样带出来", () => {
    const failure = serverFailure(
      "DATA_WINDOW_EMPTY",
      "数仓目前只有 2026-11-10 至 2026-12-09 的数据，问题要的 2026-10-01 至 2026-10-31 不在这个区间里。",
    );
    expect(failure.title).toContain("没有数据");
    expect(failure.message).toContain("2026-11-10");
    expect(failure.hint).toContain("覆盖");
  });

  it("同比缺基数给的是「改问环比」，不是重试", () => {
    const failure = serverFailure("DATA_WINDOW_NO_BASELINE", "");
    expect(failure.title).toContain("同比");
    expect(failure.hint).toContain("环比");
  });

  it("表单逐条校验结果优先于笼统 message", () => {
    const error = new ApiError(422, "INVALID_ARGUMENT", "参数校验失败", {
      errors: ["表达式不能为空", "column:dim_user.region 不在可见列里"],
    });
    const failure = describeFailure(error);
    expect(failure.message).toContain("表达式不能为空");
    expect(failure.message).toContain("不在可见列里");
  });
});