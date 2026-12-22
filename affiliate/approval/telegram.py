from __future__ import annotations

import hmac
import json
from pathlib import Path
import re
from typing import Any

from fastapi import APIRouter, Header, HTTPException
import httpx

from config.settings import settings
from affiliate.approval.decide import decide

router = APIRouter()

_APPROVE_RE = re.compile(r"^a:(\d+):(\d+)$")
_ASK_REASON_RE = re.compile(r"^r:(\d+):(\d+)$")
_UPLOADED_RE = re.compile(r"^u:(\d+):(\d+):(youtube|instagram|shopee|tiktok)$")
_REASON_PROMPT_RE = re.compile(r"Alasan penolakan video #(\d+) v(\d+)(?: \(pesan (\d+)\))?")
NO_REASON = "-"


def approver_ids() -> set[int]:
    ids: set[int] = set()
    for item in settings.telegram_approver_chat_ids.split(","):
        s = item.strip()
        if s:
            try:
                ids.add(int(s))
            except ValueError:
                pass
    return ids


def _sanitize_error(exc: Exception) -> RuntimeError:
    token = settings.telegram_bot_token
    msg = str(exc).replace(token, "[REDACTED]") if token else str(exc)
    return RuntimeError(msg)


def send_message(
    chat_id: int, text: str, reply_markup: dict[str, Any] | None = None
) -> None:
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    try:
        response = httpx.post(url, json=payload, timeout=10.0)
        response.raise_for_status()
    except Exception as e:
        raise _sanitize_error(e) from None


def send_video(
    chat_id: int,
    path: Path | str,
    caption: str,
    reply_markup: dict[str, Any] | None = None,
    *,
    width: int | None = None,
    height: int | None = None,
    duration_s: float | None = None,
) -> int:
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendVideo"
    p = Path(path)
    data: dict[str, Any] = {
        "chat_id": str(chat_id),
        "caption": caption,
        "supports_streaming": "true",
    }
    if width and height:
        data["width"] = str(width)
        data["height"] = str(height)
    if duration_s:
        data["duration"] = str(round(duration_s))
    if reply_markup is not None:
        data["reply_markup"] = json.dumps(reply_markup)

    try:
        with open(p, "rb") as f:
            files = {"video": (p.name, f, "video/mp4")}
            response = httpx.post(url, data=data, files=files, timeout=60.0)
            response.raise_for_status()
    except Exception as e:
        raise _sanitize_error(e) from None

    res_json = response.json()
    return int(res_json["result"]["message_id"])


def send_photo(chat_id: int, path: Path | str, caption: str = "") -> None:
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendPhoto"
    p = Path(path)
    try:
        with open(p, "rb") as f:
            response = httpx.post(url, data={"chat_id": str(chat_id), "caption": caption},
                                  files={"photo": (p.name, f, "image/jpeg")}, timeout=60.0)
            response.raise_for_status()
    except Exception as e:
        raise _sanitize_error(e) from None


def answer_callback(callback_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/answerCallbackQuery"
    payload = {
        "callback_query_id": callback_id,
        "text": text,
    }
    try:
        response = httpx.post(url, json=payload, timeout=10.0)
        response.raise_for_status()
    except Exception as e:
        raise _sanitize_error(e) from None


def edit_caption(chat_id: int, message_id: int, caption: str) -> None:
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/editMessageCaption"
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "message_id": message_id,
        "caption": caption,
        "reply_markup": {"inline_keyboard": []},
    }
    try:
        response = httpx.post(url, json=payload, timeout=10.0)
        response.raise_for_status()
    except httpx.HTTPStatusError as e:
        if e.response is not None and "no caption" in e.response.text.lower():
            text_url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/editMessageText"
            text_payload: dict[str, Any] = {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": caption,
                "reply_markup": {"inline_keyboard": []},
            }
            try:
                res2 = httpx.post(text_url, json=text_payload, timeout=10.0)
                res2.raise_for_status()
                return
            except Exception as e2:
                raise _sanitize_error(e2) from None
        raise _sanitize_error(e) from None
    except Exception as e:
        raise _sanitize_error(e) from None


def clear_buttons(chat_id: int, message_id: int) -> None:
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/editMessageReplyMarkup"
    payload = {"chat_id": chat_id, "message_id": message_id, "reply_markup": {"inline_keyboard": []}}
    try:
        response = httpx.post(url, json=payload, timeout=10.0)
        response.raise_for_status()
    except Exception as e:
        raise _sanitize_error(e) from None


def get_updates(offset: int | None, timeout_s: int = 30) -> list[dict[str, Any]]:
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/getUpdates"
    params: dict[str, Any] = {"timeout": timeout_s, "allowed_updates": json.dumps(["message", "callback_query"])}
    if offset is not None:
        params["offset"] = offset
    try:
        response = httpx.get(url, params=params, timeout=timeout_s + 10.0)
        response.raise_for_status()
    except Exception as e:
        raise _sanitize_error(e) from None
    return response.json()["result"]


@router.post("/telegram/webhook")
def webhook(
    update: dict, x_telegram_bot_api_secret_token: str = Header(default="")
):
    secret = settings.telegram_webhook_secret
    if not secret or not hmac.compare_digest(
        x_telegram_bot_api_secret_token.encode(), secret.encode()
    ):
        raise HTTPException(status_code=403)

    handle_update(update)
    return {"ok": True}


def handle_update(update: dict) -> None:
    approvers = approver_ids()

    message = update.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    from_id = (message.get("from") or {}).get("id")
    if chat_id in approvers and message.get("text") == "/ping":
        send_message(chat_id, "pong")
    if chat_id in approvers and from_id in approvers:
        _handle_reason_reply(chat_id, str(from_id), message)

    cb = update.get("callback_query")
    if not cb:
        return
    from_id = (cb.get("from") or {}).get("id")
    cb_msg = cb.get("message") or {}
    cb_chat_id = (cb_msg.get("chat") or {}).get("id")
    if from_id not in approvers or cb_chat_id not in approvers:
        return
    data = cb.get("data") or ""
    cb_id = cb.get("id") or ""

    if m := _ASK_REASON_RE.match(data):
        ref = f" (pesan {cb_msg['message_id']})" if cb_msg.get("message_id") else ""
        send_message(
            cb_chat_id,
            f"Alasan penolakan video #{m.group(1)} v{m.group(2)}{ref}: balas pesan ini dengan alasannya, "
            f"atau ketik {NO_REASON} untuk menolak tanpa alasan.",
            reply_markup={"force_reply": True, "input_field_placeholder": "Alasan penolakan"},
        )
        answer_callback(cb_id, "Tulis alasan penolakan")
        return

    if m := _UPLOADED_RE.match(data):
        from affiliate.publish.packs import mark_uploaded

        new = mark_uploaded(int(m.group(1)), int(m.group(2)), m.group(3), str(from_id))
        answer_callback(cb_id, "Dicatat" if new else "Sudah dicatat")
        _mark_message(cb_chat_id, cb_msg, "✅ Sudah diunggah")
        return

    if m := _APPROVE_RE.match(data):
        _approve(cb_id, cb_chat_id, cb_msg, int(m.group(1)), int(m.group(2)), str(from_id))


def _handle_reason_reply(chat_id: int, from_id: str, message: dict) -> None:
    original = message.get("reply_to_message") or {}
    if not (original.get("from") or {}).get("is_bot"):
        return
    m = _REASON_PROMPT_RE.search(original.get("text") or "")
    text = (message.get("text") or "").strip()
    if not m or not text:
        return
    note = None if text == NO_REASON else text[:1000]
    outcome = decide(int(m.group(1)), int(m.group(2)), approved=False, decided_by=from_id, note=note)
    replies = {
        "ok": "❌ Ditolak. Rencana edit baru dibuat" + (" dengan catatan ini." if note else "."),
        "already_decided": "Video ini sudah diputuskan sebelumnya.",
        "stale": "Versi ini sudah kedaluwarsa.",
    }
    send_message(chat_id, replies[outcome])
    if outcome == "ok" and m.group(3):
        clear_buttons(chat_id, int(m.group(3)))


def _approve(cb_id: str, chat_id: int, cb_msg: dict, video_id: int, plan_version: int, by: str) -> None:
    outcome = decide(video_id, plan_version, approved=True, decided_by=by)
    if outcome == "ok":
        from affiliate.publish.packs import export_soon

        answer_callback(cb_id, "Disetujui")
        _mark_message(chat_id, cb_msg, "✅ Disetujui")
        export_soon()
    elif outcome == "already_decided":
        answer_callback(cb_id, "Sudah diproses")
    elif outcome == "stale":
        answer_callback(cb_id, "Versi sudah kedaluwarsa")


def _mark_message(chat_id: int, cb_msg: dict, mark: str) -> None:
    msg_id = cb_msg.get("message_id")
    if not msg_id:
        return
    old = cb_msg.get("caption") or cb_msg.get("text") or ""
    edit_caption(chat_id, msg_id, f"{old}\n\n{mark}" if old else mark)
