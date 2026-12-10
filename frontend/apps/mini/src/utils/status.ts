/** 状态文案与配色：列表、结果页共用一份，避免各页面自己写一套判断。 */

export function statusClass(status: string): string {
  if (status === "success" || status === "done") {
    return "g";
  }
  if (status === "failed" || status === "error" || status === "timeout") {
    return "r";
  }
  return "n";
}

export function statusLabel(status: string): string {
  if (status === "success" || status === "done") {
    return "成功";
  }
  if (status === "running") {
    return "进行中";
  }
  if (status === "timeout") {
    return "超时";
  }
  if (status === "canceled") {
    return "已取消";
  }
  if (status === "failed" || status === "error") {
    return "失败";
  }
  return status;
}

/** 只有成功/完成才有结果快照；其余状态点进去只能看到「当时的问句失败在哪」。 */
export function hasSnapshot(status: string): boolean {
  return status === "success" || status === "done";
}

/** 没有快照时给用户的解释：区分「没查成」与「查成了但快照过期」。 */
export function missingSnapshotText(status: string): string {
  if (status === "running") {
    return "这次问数还在跑，稍后在历史里再看一次";
  }
  if (status === "canceled") {
    return "这次问数被取消了，没有生成结果快照";
  }
  if (status === "timeout") {
    return "这次问数超时了，没有生成结果快照";
  }
  if (status === "failed" || status === "error") {
    return "这次问数没有成功完成，没有生成结果快照";
  }
  return "这次问数没有留下结果快照";
}