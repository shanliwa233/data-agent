<script setup lang="ts">
import { onShow, onUnload } from "@dcloudio/uni-app";
import { computed, ref } from "vue";

import { answerClarify, createAsk } from "../../api/ask";
import { currentAccessToken } from "../../api/http";
import type { AskFrame, DonePayload, MpCardOut } from "../../api/types";
import { ensureSession, restoreSession } from "../../stores/session";
import { setResult } from "../../stores/result";
import { openAskStream } from "../../utils/sse";

/**
 * 问数页：一次只跑一条。阶段用后端 SSE 的 event 名直接展示，不做本地推测；
 * 澄清（clarify）是终态之一，必须就地让用户补一句，不能当「还在跑」。
 */

const question = ref("");
const phase = ref<"idle" | "asking" | "clarify" | "done" | "error">("idle");
const stageText = ref("");
const errorText = ref("");
const clarifyOptions = ref<string[]>([]);
const queryId = ref("");
const bullets = ref<string[]>([]);
let closeStream: (() => void) | null = null;

const samples = ["近7天各主播的GMV前5", "本周退款率最高的3个品类", "昨天的支付订单量"];

const busy = computed(() => phase.value === "asking");
const canSend = computed(() => question.value.trim().length > 0 && !busy.value);

const STAGE_LABEL: Record<string, string> = {
  recall: "召回表与指标…",
  generate: "生成 SQL…",
  guard: "安全校验…",
  execute: "执行查询…",
  insight: "整理结论…",
  done: "完成",
};

function stopStream(): void {
  if (closeStream) {
    closeStream();
    closeStream = null;
  }
}

function handleFrame(frame: AskFrame): void {
  const stage = frame.event === "clarify" ? "clarify" : frame.event;
  stageText.value = STAGE_LABEL[stage] ?? "处理中…";

  if (frame.event === "insight") {
    const payload = frame.payload as { bullets?: string[] };
    bullets.value = payload.bullets ?? [];
    return;
  }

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
    const payload = frame.payload as { message?: string };
    errorText.value = payload.message ?? "查询失败，请稍后重试";
    phase.value = "error";
    stopStream();
    return;
  }

  if (frame.event === "done") {
    const payload = frame.payload as unknown as DonePayload;
    const card: MpCardOut = {
      query_id: String(payload.query_id ?? queryId.value),
      question: question.value.trim(),
      headline: bullets.value,
      columns: payload.columns ?? [],
      rows: (payload.rows ?? []) as string[][],
      chart: (payload.chart ?? null) as Record<string, unknown> | null,
      total_rows: payload.row_count ?? 0,
      truncated: Boolean(payload.truncated),
      created_at: "",
    };
    setResult(card.query_id, question.value.trim(), card);
    phase.value = "done";
    stopStream();
    uni.navigateTo({ url: `/pages/result/index?queryId=${card.query_id}` });
  }
}

async function ask(): Promise<void> {
  if (!ensureSession() || !canSend.value) {
    return;
  }
  phase.value = "asking";
  stageText.value = "正在受理…";
  errorText.value = "";
  clarifyOptions.value = [];
  try {
    const accepted = await createAsk(question.value.trim());
    queryId.value = accepted.query_id;
    const token = currentAccessToken();
    closeStream = openAskStream(accepted.query_id, token, {
      onFrame: handleFrame,
      onError: (error) => {
        errorText.value = error.message;
        phase.value = "error";
      },
      onClose: () => {
        if (phase.value === "asking") {
          phase.value = "done";
        }
      },
    });
  } catch (error) {
    errorText.value = error instanceof Error ? error.message : "问数失败";
    phase.value = "error";
  }
}

async function reply(answer: string): Promise<void> {
  if (!queryId.value) {
    return;
  }
  phase.value = "asking";
  stageText.value = "按补充口径重跑…";
  try {
    await answerClarify(queryId.value, answer);
    const token = currentAccessToken();
    closeStream = openAskStream(queryId.value, token, {
      onFrame: handleFrame,
      onError: (error) => {
        errorText.value = error.message;
        phase.value = "error";
      },
      onClose: () => undefined,
    });
  } catch (error) {
    errorText.value = error instanceof Error ? error.message : "提交失败";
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
});

onUnload(stopStream);
</script>

<template>
  <view class="iq-page">
    <view class="iq-card">
      <textarea
        v-model="question"
        class="input"
        placeholder="例如：近7天各主播的GMV前5"
        :disabled="busy"
        maxlength="200"
        auto-height
      />
      <view class="actions">
        <view class="voice" @tap="useVoice">语音</view>
        <view class="iq-primary send" :class="{ disabled: !canSend }" @tap="ask">提问</view>
      </view>
      <view class="samples">
        <text v-for="item in samples" :key="item" class="sample" @tap="pickSample(item)">
          {{ item }}
        </text>
      </view>
    </view>

    <view v-if="phase === 'asking'" class="iq-card">
      <text class="iq-sub">{{ stageText }}</text>
      <view class="running-bar" />
    </view>

    <view v-if="phase === 'clarify'" class="iq-card">
      <text class="stage-title">需要确认口径</text>
      <text class="iq-sub clarify-question">{{ stageText }}</text>
      <view class="options">
        <view v-for="option in clarifyOptions" :key="option" class="iq-ghost option" @tap="reply(option)">
          {{ option }}
        </view>
      </view>
      <input class="input clarify-input" placeholder="或直接输入一句补充" @confirm="reply(question)" />
    </view>

    <view v-if="phase === 'error'" class="iq-card error-card">
      <text class="stage-title">查询未完成</text>
      <text class="iq-sub">{{ errorText }}</text>
      <view class="iq-ghost retry" @tap="ask">重试</view>
    </view>
  </view>
</template>

<style scoped>
.input {
  width: 100%;
  min-height: 64px;
  font-size: 14px;
  line-height: 1.6;
}

.actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 10px;
}

.voice {
  color: #64748b;
  font-size: 13px;
}

.send {
  width: 110px;
}

.disabled {
  opacity: 0.45;
}

.samples {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}

.sample {
  font-size: 12px;
  color: #4f46e5;
  background: #eef2ff;
  border-radius: 12px;
  padding: 4px 10px;
}

.running-bar {
  height: 3px;
  margin-top: 8px;
  border-radius: 2px;
  background: linear-gradient(90deg, #6366f1, #22d3ee);
}

.stage-title {
  font-size: 14px;
  font-weight: 600;
}

.clarify-question {
  display: block;
  margin: 6px 0 10px;
  line-height: 1.6;
}

.option {
  margin-bottom: 8px;
}

.clarify-input {
  margin-top: 4px;
  border: 1px solid #e6e9ef;
  border-radius: 7px;
  padding: 8px;
}

.error-card .retry {
  margin-top: 10px;
  width: 120px;
}
</style>