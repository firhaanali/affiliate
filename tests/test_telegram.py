import pytest
from fastapi.testclient import TestClient

from app import app
from config.settings import settings
from affiliate.approval import telegram


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "telegram_webhook_secret", "dummy-secret")
    monkeypatch.setattr(settings, "telegram_approver_chat_ids", " 123, ,456, ")
    return TestClient(app)


@pytest.mark.parametrize("secret", [None, "wrong"])
def test_rejects_missing_or_wrong_secret(client, secret):
    headers = {} if secret is None else {"X-Telegram-Bot-Api-Secret-Token": secret}
    assert client.post("/telegram/webhook", json={}, headers=headers).status_code == 403


def test_rejects_empty_configured_secret(client, monkeypatch):
    monkeypatch.setattr(settings, "telegram_webhook_secret", "")
    assert client.post("/telegram/webhook", json={}).status_code == 403


@pytest.mark.parametrize(
    "chat_id,text,expected",
    [(999, "/ping", []), (123, "/ping", [(123, "pong")]), (456, "hello", [])],
)
def test_webhook_messages(client, monkeypatch, chat_id, text, expected):
    calls = []
    monkeypatch.setattr(telegram, "send_message", lambda *args: calls.append(args))
    response = client.post(
        "/telegram/webhook",
        headers={"X-Telegram-Bot-Api-Secret-Token": "dummy-secret"},
        json={"message": {"chat": {"id": chat_id}, "text": text}},
    )
    assert response.status_code == 200
    assert calls == expected


def _cb_payload(
    from_id: int,
    chat_id: int,
    data: str,
    cb_id: str = "cb_123",
    msg_id: int = 42,
    caption: str = "Caption",
):
    return {
        "callback_query": {
            "id": cb_id,
            "from": {"id": from_id},
            "message": {
                "message_id": msg_id,
                "chat": {"id": chat_id},
                "caption": caption,
            },
            "data": data,
        }
    }


@pytest.mark.parametrize(
    "action,approved,status_text,mark",
    [("a", True, "Disetujui", "✅ Disetujui")],
)
def test_callback_approved(client, monkeypatch, action, approved, status_text, mark):
    decide_calls = []
    cb_answers = []
    caption_edits = []

    monkeypatch.setattr(
        telegram,
        "decide",
        lambda vid, ver, **kw: decide_calls.append((vid, ver, kw)) or "ok",
    )
    monkeypatch.setattr(
        telegram, "answer_callback", lambda cid, text: cb_answers.append((cid, text))
    )
    monkeypatch.setattr(
        telegram,
        "edit_caption",
        lambda cid, mid, cap: caption_edits.append((cid, mid, cap)),
    )
    exports = []
    import affiliate.publish.packs as packs

    monkeypatch.setattr(packs, "export_soon", lambda: exports.append(1))

    update = _cb_payload(
        from_id=123, chat_id=123, data=f"{action}:7:2", caption="Preview caption"
    )
    res = client.post(
        "/telegram/webhook",
        headers={"X-Telegram-Bot-Api-Secret-Token": "dummy-secret"},
        json=update,
    )
    assert res.status_code == 200
    assert res.json() == {"ok": True}

    assert decide_calls == [(7, 2, {"approved": approved, "decided_by": "123"})]
    assert cb_answers == [("cb_123", status_text)]
    assert caption_edits == [(123, 42, f"Preview caption\n\n{mark}")]
    assert exports == [1]


@pytest.mark.parametrize(
    "from_id,chat_id",
    [
        (999, 123),
        (123, 999),
        (999, 999),
    ],
)
def test_callback_unauthorized_ignored(client, monkeypatch, from_id, chat_id):
    decide_calls = []
    cb_answers = []

    monkeypatch.setattr(
        telegram,
        "decide",
        lambda vid, ver, **kw: decide_calls.append((vid, ver, kw)) or "ok",
    )
    monkeypatch.setattr(
        telegram, "answer_callback", lambda cid, text: cb_answers.append((cid, text))
    )

    update = _cb_payload(from_id=from_id, chat_id=chat_id, data="a:1:1")
    res = client.post(
        "/telegram/webhook",
        headers={"X-Telegram-Bot-Api-Secret-Token": "dummy-secret"},
        json=update,
    )
    assert res.status_code == 200
    assert res.json() == {"ok": True}
    assert decide_calls == []
    assert cb_answers == []


@pytest.mark.parametrize(
    "malformed_data",
    ["", "approve", "a", "a:1", "x:1:1", "a:one:1", "a:1:two", "a:1:1:extra"],
)
def test_callback_malformed_data_ignored(client, monkeypatch, malformed_data):
    decide_calls = []
    cb_answers = []

    monkeypatch.setattr(
        telegram,
        "decide",
        lambda vid, ver, **kw: decide_calls.append((vid, ver, kw)) or "ok",
    )
    monkeypatch.setattr(
        telegram, "answer_callback", lambda cid, text: cb_answers.append((cid, text))
    )

    update = _cb_payload(from_id=123, chat_id=123, data=malformed_data)
    res = client.post(
        "/telegram/webhook",
        headers={"X-Telegram-Bot-Api-Secret-Token": "dummy-secret"},
        json=update,
    )
    assert res.status_code == 200
    assert res.json() == {"ok": True}
    assert decide_calls == []
    assert cb_answers == []


@pytest.mark.parametrize(
    "outcome,expected_answer",
    [
        ("already_decided", "Sudah diproses"),
        ("stale", "Versi sudah kedaluwarsa"),
    ],
)
def test_callback_stale_or_already_decided(
    client, monkeypatch, outcome, expected_answer
):
    cb_answers = []
    caption_edits = []

    monkeypatch.setattr(telegram, "decide", lambda *a, **kw: outcome)
    monkeypatch.setattr(
        telegram, "answer_callback", lambda cid, text: cb_answers.append((cid, text))
    )
    monkeypatch.setattr(
        telegram,
        "edit_caption",
        lambda cid, mid, cap: caption_edits.append((cid, mid, cap)),
    )

    update = _cb_payload(from_id=123, chat_id=123, data="a:5:1")
    res = client.post(
        "/telegram/webhook",
        headers={"X-Telegram-Bot-Api-Secret-Token": "dummy-secret"},
        json=update,
    )
    assert res.status_code == 200
    assert res.json() == {"ok": True}
    assert cb_answers == [("cb_123", expected_answer)]
    assert caption_edits == []


def test_approver_ids_parsing(monkeypatch):
    monkeypatch.setattr(
        settings, "telegram_approver_chat_ids", "111, 222, invalid, , 333 "
    )
    assert telegram.approver_ids() == {111, 222, 333}


def test_send_video_and_token_redaction(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "telegram_bot_token", "secret_bot_token_123")
    fake_video = tmp_path / "vid.mp4"
    fake_video.write_bytes(b"dummy video content")

    recorded_posts = []

    def fake_post(url, **kw):
        recorded_posts.append((url, kw))

        class FakeResponse:
            def raise_for_status(self):
                pass

            def json(self):
                return {"ok": True, "result": {"message_id": 99}}

        return FakeResponse()

    monkeypatch.setattr(telegram.httpx, "post", fake_post)

    msg_id = telegram.send_video(
        123,
        fake_video,
        "caption text",
        reply_markup={"k": "v"},
        width=1080,
        height=1920,
        duration_s=21.6,
    )
    assert msg_id == 99
    sent = recorded_posts[0][1]["data"]
    assert (
        sent["supports_streaming"],
        sent["width"],
        sent["height"],
        sent["duration"],
    ) == (
        "true",
        "1080",
        "1920",
        "22",
    )
    assert len(recorded_posts) == 1
    assert "secret_bot_token_123" in recorded_posts[0][0]

    def failing_post(url, **kw):
        raise RuntimeError(f"Failed connecting to {url}")

    monkeypatch.setattr(telegram.httpx, "post", failing_post)
    with pytest.raises(RuntimeError) as exc_info:
        telegram.send_video(123, fake_video, "caption")
    assert "secret_bot_token_123" not in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)


def test_get_updates_passes_offset_and_redacts_token(monkeypatch):
    monkeypatch.setattr(settings, "telegram_bot_token", "secret_bot_token_123")
    seen = {}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"result": [{"update_id": 7}]}

    def fake_get(url, **kw):
        seen["url"], seen["params"] = url, kw["params"]
        return Response()

    monkeypatch.setattr(telegram.httpx, "get", fake_get)
    assert telegram.get_updates(5) == [{"update_id": 7}]
    assert seen["params"]["offset"] == 5 and seen["url"].endswith("/getUpdates")

    def failing_get(url, **kw):
        raise RuntimeError(f"boom {url}")

    monkeypatch.setattr(telegram.httpx, "get", failing_get)
    with pytest.raises(RuntimeError) as exc_info:
        telegram.get_updates(None)
    assert "secret_bot_token_123" not in str(exc_info.value)


def test_poll_once_advances_offset_and_survives_handler_errors(monkeypatch):
    from scripts import telegram_poll

    handled = []

    def fake_handle(update):
        handled.append(update["update_id"])
        if update["update_id"] == 10:
            raise ValueError("bad update")

    monkeypatch.setattr(
        telegram, "get_updates", lambda offset: [{"update_id": 10}, {"update_id": 11}]
    )
    monkeypatch.setattr(telegram, "handle_update", fake_handle)
    assert telegram_poll.poll_once(None) == 12
    assert handled == [10, 11]


def _post(client, update):
    res = client.post(
        "/telegram/webhook",
        headers={"X-Telegram-Bot-Api-Secret-Token": "dummy-secret"},
        json=update,
    )
    assert res.status_code == 200


@pytest.fixture()
def spies(monkeypatch):
    calls = {"decide": [], "answers": [], "messages": [], "edits": [], "uploaded": []}
    monkeypatch.setattr(
        telegram,
        "decide",
        lambda vid, ver, **kw: calls["decide"].append((vid, ver, kw)) or "ok",
    )
    monkeypatch.setattr(
        telegram, "answer_callback", lambda cid, text: calls["answers"].append(text)
    )
    monkeypatch.setattr(
        telegram,
        "send_message",
        lambda chat_id, text, **kw: calls["messages"].append((text, kw)),
    )
    monkeypatch.setattr(
        telegram, "edit_caption", lambda cid, mid, cap: calls["edits"].append(cap)
    )
    calls["cleared"] = []
    monkeypatch.setattr(
        telegram, "clear_buttons", lambda cid, mid: calls["cleared"].append((cid, mid))
    )
    import affiliate.publish.packs as packs

    monkeypatch.setattr(
        packs, "mark_uploaded", lambda *a: calls["uploaded"].append(a) or True
    )
    monkeypatch.setattr(
        packs, "export_soon", lambda: calls.setdefault("exports", []).append(1)
    )
    return calls


def _reply(text, prompt, from_id=123, prompt_from_bot=True):
    return {
        "update_id": 2,
        "message": {
            "message_id": 50,
            "from": {"id": from_id},
            "chat": {"id": 123},
            "text": text,
            "reply_to_message": {
                "message_id": 49,
                "text": prompt,
                "from": {"id": 1, "is_bot": prompt_from_bot},
            },
        },
    }


def test_reject_button_asks_for_reason_without_deciding(client, spies):
    _post(client, _cb_payload(from_id=123, chat_id=123, data="r:7:2"))
    assert spies["decide"] == []
    text, kw = spies["messages"][0]
    assert "Alasan penolakan video #7 v2 (pesan 42)" in text
    assert kw["reply_markup"]["force_reply"] is True
    assert spies["answers"] == ["Tulis alasan penolakan"]


@pytest.mark.parametrize(
    "reply,note", [("Hook kurang kuat", "Hook kurang kuat"), ("-", None)]
)
def test_reason_reply_rejects_with_note(client, spies, reply, note):
    prompt = "Alasan penolakan video #7 v2: balas pesan ini dengan alasannya"
    _post(client, _reply(reply, prompt))
    assert spies["decide"] == [
        (7, 2, {"approved": False, "decided_by": "123", "note": note})
    ]
    assert spies["messages"][0][0].startswith("❌ Ditolak")
    assert spies["cleared"] == []


def test_reason_reply_removes_buttons_from_preview(client, spies):
    _post(
        client,
        _reply(
            "Hook kurang kuat",
            "Alasan penolakan video #7 v2 (pesan 42): balas pesan ini",
        ),
    )
    assert spies["decide"][0][:2] == (7, 2)
    assert spies["cleared"] == [(123, 42)]


def test_reason_reply_keeps_buttons_when_already_decided(client, spies, monkeypatch):
    monkeypatch.setattr(telegram, "decide", lambda *a, **kw: "already_decided")
    _post(client, _reply("alasan", "Alasan penolakan video #7 v2 (pesan 42): balas"))
    assert spies["cleared"] == []


def test_reason_reply_ignored_from_stranger_or_unrelated_message(client, spies):
    _post(client, _reply("alasan", "Alasan penolakan video #7 v2", from_id=999))
    _post(client, _reply("halo", "pesan lain"))
    _post(
        client, _reply("alasan", "Alasan penolakan video #7 v2", prompt_from_bot=False)
    )
    assert spies["decide"] == []


def test_uploaded_button_records_and_marks_message(client, spies):
    _post(
        client,
        _cb_payload(
            from_id=123, chat_id=123, data="u:7:2:tiktok", caption="Paket TikTok"
        ),
    )
    assert spies["uploaded"] == [(7, 2, "tiktok", "123")]
    assert spies["answers"] == ["Dicatat"]
    assert spies["edits"] == ["Paket TikTok\n\n✅ Sudah diunggah"]
