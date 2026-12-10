import { describe, expect, it } from "vitest";

import { lokiExploreUrl, tempoExploreUrl } from "./grafana";

const BASE = "http://localhost:3010";

interface Query {
  refId: string;
  datasource: { uid: string; type: string };
  expr?: string;
  query?: string;
  queryType?: string;
}

interface Pane {
  datasource: string;
  queries: Query[];
  range: { from: string; to: string };
}

/** 把生成出来的深链拆回 panes，验证的是 Grafana 真正会解析的那部分。 */
function paneOf(url: string, key: string): Pane {
  const parsed = new URL(url);
  expect(parsed.pathname).toBe("/explore");
  expect(parsed.searchParams.get("schemaVersion")).toBe("1");
  expect(parsed.searchParams.get("orgId")).toBe("1");
  const panes = JSON.parse(parsed.searchParams.get("panes") ?? "{}") as Record<string, Pane>;
  const pane = panes[key];
  if (!pane) throw new Error(`深链里没有 pane ${key}`);
  return pane;
}

function firstQuery(pane: Pane): Query {
  const query = pane.queries[0];
  if (!query) throw new Error("pane 里没有 query");
  return query;
}

describe("Grafana Explore 深链", () => {
  it("Loki 深链预置 Loki 数据源与服务名过滤", () => {
    const pane = paneOf(lokiExploreUrl(BASE), "loki");
    const query = firstQuery(pane);
    expect(pane.datasource).toBe("loki");
    expect(query.datasource).toEqual({ uid: "loki", type: "loki" });
    expect(query.queryType).toBe("range");
    expect(query.expr).toBe('{service_name="insightql"}');
  });

  it("日志深链带上 trace_id 过滤，且首尾空格被裁掉", () => {
    const pane = paneOf(lokiExploreUrl(BASE, "  34fd9fe733e46baea27c18283ce19c93 "), "loki");
    expect(firstQuery(pane).expr).toBe(
      '{service_name="insightql"} | trace_id="34fd9fe733e46baea27c18283ce19c93"',
    );
  });

  it("Tempo 深链按 trace_id 直开，无 trace_id 时退到 TraceQL 搜索", () => {
    const withId = firstQuery(paneOf(tempoExploreUrl(BASE, "abc123"), "tempo"));
    expect(withId.queryType).toBe("traceId");
    expect(withId.query).toBe("abc123");

    const withoutId = firstQuery(paneOf(tempoExploreUrl(BASE), "tempo"));
    expect(withoutId.queryType).toBe("traceql");
    expect(withoutId.query).toBe("{}");
  });

  it("基础地址末尾斜杠不会拼出双斜杠", () => {
    const url = lokiExploreUrl(`${BASE}/`);
    expect(url).toContain(`${BASE}/explore?`);
    expect(url).not.toContain("//explore");
  });
});