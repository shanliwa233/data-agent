<script setup lang="ts">
import { onShow, onUnload } from "@dcloudio/uni-app";
import { describeFailureText, serverFailure } from "@insightql/api";
import { computed, ref } from "vue";

import { answerClarify, createAsk, loadDetail } from "../../api/ask";
import { currentAccessToken } from "../../api/http";
import type { AskFrame, DonePayload, MpCardOut } from "../../api/types";
import { ensureSession, restoreSession, session } from "../../stores/session";
import { setResult } from "../../stores/result";
import { openAskStream } from "../../utils/sse";

/**
 * 问数页：一次只跑一条。阶段用后端 SSE 的 event 名直接展示，不做本地推测；
 * 澄清（clarify）是终态之一，必须就地让用户补一句，不能当「还在跑」。
 */

const question = ref("");
const askedQuestion = ref("");
const phase = ref<"idle" | "asking" | "clarify" | "done" | "error">("idle");
const stageText = ref("");
const errorText = ref("");
const clarifyOptions = ref<string[]>([]);
const queryId = ref("");
const bullets = ref<string[]>([]);
const reached = ref(0);
let closeStream: (() => void) | null = null;

const samples = ["近7天各主播的GMV前5", "本周退款率最高的3个品类", "昨天的支付订单量"];

const STAGES: ReadonlyArray<{ key: string; label: string }> = [
  { key: "recall", label: "召回" },
  { key: "generate", label: "生成 SQL" },
  { key: "guard", label: "安全校验" },
  { key: "execute", label: "执行" },
  { key: "insight", label: "结论" },
  { key: "done", label: "完成" },
];

const STAGE_LABEL: Record<string, string> = {
  recall: "召回表与指标…",
  generate: "生成 SQL…",
  guard: "安全校验…",
  execute: "执行查询…",
  insight: "整理结论…",
  done: "完成",
};

const busy = computed(() => phase.value === "asking");
const canSend = computed(() => question.value.trim().length > 0 && !busy.value);
const scopeText = computed(() =>
  session.orgPath ? `当前可见范围：${session.orgPath}` : "权限由统一认证中心实时下发",
);

function stopStream(): void {
  if (closeStream) {
    closeStream();
    closeStream = null;
  }
}

/**
 * 流的收尾兜底：没收到 `done` 帧就断流时，不能把 `phase` 悄悄置成 done（页面会一片空白），
 * 而是回头问一次详情接口——成功就跳结果页，失败/查不到才报错。
 */
async function settleStream(): Promise<void> {
  if (phase.value !== "asking") {
    return;
  }
  const id = queryId.value;
  if (!id) {
    errorText.value = "连接中断，没拿到结果，请重试";
    phase.value = "error";
    return;
  }
  try {
    const detail = await loadDetail(id);
    if (detail.status === "success") {
      phase.value = "done";
      uni.navigateTo({
        url: `/pages/result/index?queryId=${id}&status=success&question=${encodeURIComponent(askedQuestion.value)}`,
      });
      return;
    }
    errorText.value = `这次问数没有成功完成（${detail.status}），没有生成结果`;
    phase.value = "error";
  } catch {
    errorText.value = "连接中断，没拿到结果，请重试";
    phase.value = "error";
  }
}

function advanceTo(event: string): void {
  const index = STAGES.findIndex((stage) => stage.key === event);
  if (index >= 0) {
    reached.value = index;
  }
}

function handleFrame(frame: AskFrame): void {
  const stage = frame.event === "clarify" ? "clarify" : frame.event;
  stageText.value = STAGE_LABEL[stage] ?? "处理中…";

  if (frame.event === "insight") {
    const payload = frame.payload as { bullets?: string[] };
    bullets.value = payload.bullets ?? [];
    advanceTo("insight");
    return;
  }

  advanceTo(frame.event);

  if (frame.event === "clarify") {
    const payload = frame.payload as { question?: string; options?: { label?: string }[] };
    clarifyOptions.value = (payload.options ?? [])
      .map((option) => option.label ?? "")
      .filter((label) => label.length > 0);
    phase.value = "clarify";
    stageText.value = String(payload.question ?? "请补充一句口径");
    stopStream();
    return;
  }

  if (frame.event === "error") {
    // SSE 的错误帧带 code 与 trace_id：走统一文案层，别再直接展示后端原话。
    const payload = frame.payload as { code?: string; message?: string; trace_id?: string };
    const failure = serverFailure(
      String(payload.code ?? "UPSTREAM_UNAVAILABLE"),
      String(payload.message ?? ""),
      payload.trace_id ?? null,
    );
    errorText.value = `${failure.title}：${failure.message}`;
    phase.value = "error";
    stopStream();
    return;
  }

  if (frame.event === "done") {
    const payload = frame.payload as unknown as DonePayload;
    const card: MpCardOut = {
      query_id: String(payload.query_id ?? queryId.value),
      question: askedQuestion.value || question.value.trim(),
      headline: bullets.value,
      columns: payload.columns ?? [],
      rows: (payload.rows ?? []) as string[][],
      chart: (payload.chart ?? null) as Record<string, unknown> | null,
      total_rows: payload.row_count ?? 0,
      truncated: Boolean(payload.truncated),
      created_at: "",
    };
    setResult(card.query_id, card.question, card);
    phase.value = "done";
    stopStream();
    uni.navigateTo({ url: `/pages/result/index?queryId=${card.query_id}` });
  }
}

async function ask(): Promise<void> {
  if (!ensureSession() || !canSend.value) {
    return;
  }
  askedQuestion.value = question.value.trim();
  phase.value = "asking";
  stageText.value = "正在受理…";
  reached.value = 0;
  bullets.value = [];
  errorText.value = "";
  clarifyOptions.value = [];
  try {
    const accepted = await createAsk(askedQuestion.value);
    queryId.value = accepted.query_id;
    const token = currentAccessToken();
    closeStream = openAskStream(accepted.query_id, token, {
      onFrame: handleFrame,
      onError: (error) => {
        errorText.value = describeFailureText(error);
        phase.value = "error";
      },
      onClose: () => {
        void settleStream();
      },
    });
  } catch (error) {
    errorText.value = describeFailureText(error);
    phase.value = "error";
  }
}

async function reply(answer: string): Promise<void> {
  if (!queryId.value) {
    return;
  }
  phase.value = "asking";
  stageText.value = "按补充口径重跑…";
  reached.value = 0;
  try {
    await answerClarify(queryId.value, answer);
    const token = currentAccessToken();
    closeStream = openAskStream(queryId.value, token, {
      onFrame: handleFrame,
      onError: (error) => {
        errorText.value = describeFailureText(error);
        phase.value = "error";
      },
      onClose: () => {
        void settleStream();
      },
    });
  } catch (error) {
    errorText.value = describeFailureText(error);
    phase.value = "error";
  }
}

function pickSample(text: string): void {
  question.value = text;
}

function useVoice(): void {
  uni.showToast({ title: "语音提问未开通", icon: "none" });
}

onShow(async () => {
  await restoreSession();
  ensureSession();
  // 首页「推荐问题」与结果页「重跑」用一次性缓存交接，读完即清，避免下次进页面又自动带上。
  const pending = uni.getStorageSync("iq.pendingQuestion");
  if (typeof pending === "string" && pending.length > 0) {
    question.value = pending;
    uni.removeStorageSync("iq.pendingQuestion");
    // 只有用户明确点了「按原问题重跑」才自动发；推荐问题仍是填进输入框等确认。
    const autoAsk = uni.getStorageSync("iq.autoAsk");
    uni.removeStorageSync("iq.autoAsk");
    if (autoAsk === "1") {
      void ask();
    }
  }
});

onUnload(stopStream);
</script>

<template>
  <view class="chat">
    <view class="stream">
      <view class="mrow">
        <view class="mavatar">
          IQ
        </view>
        <view class="mbubble">
          <text class="xs muted">
            数据助手
          </text>
          <text class="bubble__text">
            你好，我可以帮你查销售、退款、库存等数据。只做只读查询，行级权限在生成前就已注入。
          </text>
          <text class="xs muted scope">
            {{ scopeText }}
          </text>
        </view>
      </view>

      <view
        v-if="askedQuestion"
        class="mrow mrow--me"
      >
        <view class="mbubble mbubble--me">
          {{ askedQuestion }}
        </view>
      </view>

      <view
        v-if="phase === 'asking'"
        class="mrow"
      >
        <view class="mavatar">
          IQ
        </view>
        <view class="mbubble">
          <view class="steps">
            <view
              v-for="(stage, index) in STAGES"
              :key="stage.key"
              class="step"
              :class="{ 'step--done': index < reached, 'step--on': index === reached }"
            >
              <text class="step__mark">
                {{ index < reached ? "✓" : index === reached ? "…" : "·" }}
              </text>
              <text>{{ stage.label }}</text>
            </view>
          </view>
          <text class="xs muted stage-text">
            {{ stageText }}
          </text>
          <view class="running-bar" />
        </view>
      </view>

      <view
        v-if="phase === 'clarify'"
        class="mrow"
      >
        <view class="mavatar">
          IQ
        </view>
        <view class="mbubble mbubble--warn">
          <text class="xs warn-title">
            需要确认口径
          </text>
          <text class="bubble__text">
            {{ stageText }}
          </text>
          <view class="pills">
            <text
              v-for="option in clarifyOptions"
              :key="option"
              class="pill"
              @tap="reply(option)"
            >
              {{ option }}
            </text>
          </view>
          <input
            v-model="question"
            class="clarify-input"
            placeholder="或直接输入一句补充"
            confirm-type="send"
            @confirm="reply(question)"
          >
        </view>
      </view>

      <view
        v-if="phase === 'error'"
        class="mrow"
      >
        <view class="mavatar mavatar--danger">
          !
        </view>
        <view class="mbubble mbubble--danger">
          <text class="xs danger-title">
            查询未完成
          </text>
          <text class="bubble__text">
            {{ errorText }}
          </text>
          <view
            class="iq-ghost retry"
            @tap="ask"
          >
            重试
          </view>
        </view>
      </view>

      <view
        v-if="phase === 'idle'"
        class="samples"
      >
        <text class="mtitle">
          试试这些
        </text>
        <view class="pills">
          <text
            v-for="item in samples"
            :key="item"
            class="pill"
            @tap="pickSample(item)"
          >
            {{ item }}
          </text>
        </view>
      </view>
    </view>

    <view class="composer">
      <view
        class="voice"
        @tap="useVoice"
      >
        语音
      </view>
      <textarea
        v-model="question"
        class="composer__input"
        placeholder="继续追问，例如“下钻家电三级类目”"
        :disabled="busy"
        maxlength="200"
        auto-height
        :show-confirm-bar="false"
        confirm-type="send"
        @confirm="ask"
      />
      <view
        class="send"
        :class="{ 'send--off': !canSend }"
        @tap="ask"
      >
        发送
      </view>
    </view>
  </view>
</template>

<style scoped>
.chat {
  display: flex;
  flex-direction: column;
  /* 同 .iq-page：H5 的 100vh 含导航栏与 tabBar，减掉才不会平白多一条滚动条。 */
  min-height: calc(100vh - var(--window-top, 0px) - var(--window-bottom, 0px));
  padding: 12px 12px 0;
  box-sizing: border-box;
  background: #f5f6f8;
}

.stream {
  flex: 1;
}

.mrow {
  display: flex;
  gap: 8px;
  margin-bottom: 10px;
}

.mrow--me {
  justify-content: flex-end;
}

.mbubble {
  flex: 1;
  min-width: 0;
  padding: 10px 12px;
  border: 1px solid #eef1f6;
  border-radius: 12px;
  background: #ffffff;
  color: #1e293b;
  font-size: 12px;
  line-height: 1.65;
}

.mbubble--me {
  flex: 0 1 auto;
  max-width: 76%;
  margin-left: 52px;
  border-color: #4f46e5;
  background: #4f46e5;
  color: #ffffff;
}

.mbubble--warn {
  border-color: #fde68a;
  background: #fffbeb;
}

.mbubble--danger {
  border-color: #fecaca;
  background: #fef2f2;
}

.mavatar {
  background: #4f46e5;
}

.mavatar--danger {
  background: #b91c1c;
  font-size: 12px;
}

.bubble__text {
  display: block;
  margin-top: 4px;
  line-height: 1.65;
}

.scope {
  display: block;
  margin-top: 6px;
}

.warn-title {
  color: #b45309;
  font-size: 10.5px;
}

.danger-title {
  color: #b91c1c;
  font-size: 10.5px;
}

.steps {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.step {
  display: flex;
  align-items: center;
  gap: 3px;
  padding: 2px 6px;
  border: 1px solid #eef1f6;
  border-radius: 5px;
  background: #f8fafc;
  color: #94a3b8;
  font-size: 9.5px;
}

.step__mark {
  font-size: 9px;
}

.step--done {
  border-color: #d1fae5;
  background: #ecfdf5;
  color: #047857;
}

.step--on {
  border-color: #e0e7ff;
  background: #eef2ff;
  color: #4338ca;
  font-weight: 600;
}

.stage-text {
  display: block;
  margin-top: 8px;
}

.running-bar {
  height: 3px;
  margin-top: 8px;
  border-radius: 2px;
  background: linear-gradient(90deg, #6366f1, #22d3ee);
}

.pills {
  margin-top: 8px;
}

.pill {
  margin: 0 6px 6px 0;
}

.clarify-input {
  height: 32px;
  margin-top: 4px;
  padding: 0 10px;
  border: 1px solid #e6e9ef;
  border-radius: 8px;
  background: #ffffff;
  font-size: 12px;
}

.retry {
  width: 110px;
  height: 32px;
  margin-top: 8px;
  line-height: 32px;
}

.samples {
  padding: 2px 2px 8px;
}

.composer {
  display: flex;
  align-items: flex-end;
  gap: 8px;
  margin: 0 -12px;
  padding: 8px 10px;
  border-top: 1px solid #eef1f6;
  background: #ffffff;
}

.voice {
  flex: 0 0 auto;
  padding-bottom: 8px;
  color: #64748b;
  font-size: 11px;
}

.composer__input {
  flex: 1;
  min-height: 34px;
  max-height: 88px;
  padding: 8px 12px;
  border-radius: 18px;
  background: #f4f6f9;
  color: #0f172a;
  font-size: 11.5px;
  line-height: 1.5;
  box-sizing: border-box;
}

.send {
  flex: 0 0 auto;
  padding: 6px 12px;
  border-radius: 14px;
  background: #4f46e5;
  color: #ffffff;
  font-size: 11px;
  font-weight: 600;
}

.send--off {
  opacity: 0.4;
}
</style>
