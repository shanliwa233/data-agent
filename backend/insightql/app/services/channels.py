"""推送通道（P2-14 / P2-17）：飞书、企微、邮件、小程序订阅消息。

- 飞书自定义机器人：有 secret 时按「timestamp\\nsecret」做 HMAC-SHA256 签名；
- 企微群机器人：webhook key 本身即凭据，不做额外签名；
- 邮件：SMTP + STARTTLS，正文用 HTML 表格；
- 小程序：需要微信 access_token 与模板 ID，本阶段未接入，明确返回 unsupported，不假装成功。

凭据缺省时进入 dry-run：只校验与限流、记录将发送的内容，返回 `dry_run=True`。
`target` 以 `dry://` 开头也走 dry-run，联调与演练不需要真实群。
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import html
import smtplib
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Any

import httpx

from app.core.config import Settings

_LIMIT_PER_MINUTE = 5
_SEND_TIMEOUT_S = 10.0


@dataclass
class PushResult:
    ok: bool
    channel: str
    detail: str = ""
    status_code: int | None = None
    dry_run: bool = False


@dataclass
class _Limiter:
    """每通道每目标每分钟最多 5 条：防止把群刷屏，也防止重试风暴。"""

    hits: dict[tuple[str, str], deque[float]] = field(
        default_factory=lambda: defaultdict(deque)
    )

    def allow(self, channel: str, target: str, now: float | None = None) -> bool:
        moment = now if now is not None else time.monotonic()
        bucket = self.hits[(channel, target)]
        while bucket and moment - bucket[0] > 60:
            bucket.popleft()
        if len(bucket) >= _LIMIT_PER_MINUTE:
            return False
        bucket.append(moment)
        return True


limiter = _Limiter()


def feishu_sign(timestamp: str, secret: str) -> str:
    """飞书签名算法：以 `timestamp\\nsecret` 为密钥对空串做 HMAC-SHA256 再 base64。"""
    string_to_sign = f"{timestamp}\n{secret}".encode()
    digest = hmac.new(string_to_sign, b"", digestmod=hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


def render_text(title: str, columns: list[str], rows: list[list[Any]], note: str) -> str:
    """纯文本摘要：标题 + 口径说明 + 前 5 行；不把整份结果集塞进群消息。"""
    lines = [f"【{title}】", note]
    if columns:
        lines.append(" | ".join(columns))
    for row in rows[:5]:
        lines.append(" | ".join("" if cell is None else str(cell) for cell in row))
    if len(rows) > 5:
        lines.append(f"……共 {len(rows)} 行，完整数据请到 InsightQL 查看")
    return "\n".join(lines)


def render_html(title: str, columns: list[str], rows: list[list[Any]], note: str) -> str:
    head = "".join(f"<th>{html.escape(str(col))}</th>" for col in columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape('' if c is None else str(c))}</td>" for c in row) + "</tr>"
        for row in rows[:20]
    )
    return (
        f"<h3>{html.escape(title)}</h3><p>{html.escape(note)}</p>"
        f"<table border='1' cellspacing='0' cellpadding='4'><thead><tr>{head}</tr></thead>"
        f"<tbody>{body}</tbody></table>"
        f"<p>共 {len(rows)} 行，完整数据请到 InsightQL 查看。</p>"
    )


def _is_dry(target: str, configured: bool) -> bool:
    return (not configured) or target.startswith("dry://")


async def push(
    settings: Settings,
    *,
    channel: str,
    target: str,
    title: str,
    columns: list[str],
    rows: list[list[Any]],
    note: str = "数据范围：创建人视角",
) -> PushResult:
    if not limiter.allow(channel, target):
        return PushResult(False, channel, "该目标每分钟超过 5 条，已限流")

    text = render_text(title, columns, rows, note)

    if channel == "feishu":
        secret = settings.feishu_sign_secret.get_secret_value()
        if _is_dry(target, bool(secret)):
            return PushResult(True, channel, "dry-run：未配置飞书签名密钥", dry_run=True)
        payload: dict[str, Any] = {
            "msg_type": "text",
            "content": {"text": text},
        }
        if secret:
            timestamp = str(int(time.time()))
            payload["timestamp"] = timestamp
            payload["sign"] = feishu_sign(timestamp, secret)
        return await _post_json(target, payload, channel)

    if channel == "wecom":
        if _is_dry(target, bool(target)):
            return PushResult(True, channel, "dry-run：target 为空", dry_run=True)
        payload = {"msgtype": "text", "text": {"content": text}}
        return await _post_json(target, payload, channel)

    if channel == "email":
        if _is_dry(target, bool(settings.smtp_host and settings.smtp_from)):
            return PushResult(True, channel, "dry-run：未配置 SMTP", dry_run=True)
        return await _send_email(settings, target, title, columns, rows, note)

    if channel == "miniapp":
        return PushResult(
            False, channel, "小程序订阅消息需要微信 access_token 与模板 ID，本阶段未接入"
        )

    return PushResult(False, channel, f"未知通道：{channel}")


async def _post_json(url: str, payload: dict[str, Any], channel: str) -> PushResult:
    try:
        async with httpx.AsyncClient(timeout=_SEND_TIMEOUT_S) as client:
            response = await client.post(url, json=payload)
    except httpx.HTTPError as exc:
        return PushResult(False, channel, f"发送失败：{exc.__class__.__name__}")
    if response.status_code != 200:
        return PushResult(False, channel, f"HTTP {response.status_code}", response.status_code)
    body = response.text[:200]
    # 飞书/企微都用 code/errcode 表达业务失败，HTTP 200 不代表送达。
    lowered = body.lower()
    if '"code":0' in lowered or '"errcode":0' in lowered:
        return PushResult(True, channel, "已送达", 200)
    return PushResult(False, channel, f"通道返回异常：{body}", 200)


def _send_email_sync(
    settings: Settings,
    target: str,
    title: str,
    columns: list[str],
    rows: list[list[Any]],
    note: str,
) -> None:
    message = EmailMessage()
    message["Subject"] = f"[InsightQL] {title}"
    message["From"] = settings.smtp_from
    message["To"] = target
    message.set_content(render_text(title, columns, rows, note))
    message.add_alternative(render_html(title, columns, rows, note), subtype="html")
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=_SEND_TIMEOUT_S) as smtp:
        smtp.starttls()
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password.get_secret_value())
        smtp.send_message(message)


async def _send_email(
    settings: Settings,
    target: str,
    title: str,
    columns: list[str],
    rows: list[list[Any]],
    note: str,
) -> PushResult:
    try:
        await asyncio.to_thread(_send_email_sync, settings, target, title, columns, rows, note)
    except Exception as exc:  # noqa: BLE001 - 通道失败只影响本次推送
        return PushResult(False, "email", f"邮件发送失败：{exc.__class__.__name__}")
    return PushResult(True, "email", "已发送")
