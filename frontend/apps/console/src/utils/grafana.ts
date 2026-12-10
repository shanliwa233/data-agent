/** Grafana Explore 深链：Loki 与 Tempo 都是纯 API 服务，根路径没有页面（打开即 404）。
 *
 *  能看日志与链路的 UI 只有 Grafana Explore，所以入口一律指向它，并把数据源与
 *  过滤条件预置进 URL。URL 结构见 Grafana 文档「Generating Explore URLs from
 *  external tools」：`/explore?panes=<urlencoded JSON>&schemaVersion=1&orgId=<id>`。
 *
 *  datasource uid 必须与 `infra/observability/grafana/provisioning/datasources/datasources.yaml`
 *  保持一致；即使对不上，链接也只会落到 Explore 首页，不会 404。
 */

const LOKI_UID = "loki";
const TEMPO_UID = "tempo";
const ORG_ID = 1;
/** 与业务日志/Trace 的保留期无关，只是打开页面时的默认时间窗 */
const DEFAULT_RANGE: { from: string; to: string } = { from: "now-3h", to: "now" };
const SERVICE_NAME = "insightql";

interface GrafanaQuery {
  refId: string;
  datasource: { uid: string; type: string };
  expr?: string;
  query?: string;
  queryType?: string;
}

interface GrafanaPane {
  datasource: string;
  queries: GrafanaQuery[];
  range: { from: string; to: string };
}

function exploreUrl(base: string, pane: GrafanaPane): string {
  const root = base.replace(/\/+$/, "");
  const panes = encodeURIComponent(JSON.stringify({ [pane.datasource]: pane }));
  return `${root}/explore?schemaVersion=1&orgId=${ORG_ID}&panes=${panes}`;
}

/** 日志：带 trace_id 时精确捞同一次问数，不带时按服务名看最近日志。 */
export function lokiExploreUrl(base: string, traceId?: string): string {
  const id = traceId?.trim();
  const expr = id
    ? `{service_name="${SERVICE_NAME}"} | trace_id="${id}"`
    : `{service_name="${SERVICE_NAME}"}`;
  return exploreUrl(base, {
    datasource: LOKI_UID,
    queries: [
      {
        refId: "A",
        datasource: { uid: LOKI_UID, type: "loki" },
        expr,
        queryType: "range",
      },
    ],
    range: DEFAULT_RANGE,
  });
}

/** 链路：带 trace_id 直接开该条链路；不带时进 TraceQL 搜索。 */
export function tempoExploreUrl(base: string, traceId?: string): string {
  const id = traceId?.trim();
  const query: GrafanaQuery = id
    ? {
        refId: "A",
        datasource: { uid: TEMPO_UID, type: "tempo" },
        queryType: "traceId",
        query: id,
      }
    : {
        refId: "A",
        datasource: { uid: TEMPO_UID, type: "tempo" },
        queryType: "traceql",
        query: "{}",
      };
  return exploreUrl(base, { datasource: TEMPO_UID, queries: [query], range: DEFAULT_RANGE });
}