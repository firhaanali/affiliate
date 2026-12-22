import pytest

from scripts import preflight


def test_main_reports_failures_without_raising(monkeypatch, capsys):
    def boom():
        raise RuntimeError("down")

    monkeypatch.setattr(preflight, "CHECKS", [("good", lambda: "fine"), ("bad", boom)])
    assert preflight.main() == 1
    out = capsys.readouterr().out
    assert "OK    good: fine" in out and "FAIL  bad: RuntimeError: down" in out


def test_main_passes_when_all_checks_pass(monkeypatch):
    monkeypatch.setattr(preflight, "CHECKS", [("good", lambda: "fine")])
    assert preflight.main() == 0


def test_account_checks_only_when_auto_publish(monkeypatch):
    monkeypatch.setattr(preflight.settings, "drive_refresh_token", "")
    monkeypatch.setattr(preflight.settings, "auto_publish", False)
    names = [n for n, _ in preflight.active_checks()]
    assert "youtube account" not in names and "instagram account" not in names and "drive packs" not in names
    monkeypatch.setattr(preflight.settings, "auto_publish", True)
    monkeypatch.setattr(preflight.settings, "drive_refresh_token", "tok")
    names = [n for n, _ in preflight.active_checks()]
    assert {"youtube account", "instagram account", "peak times", "drive packs"} <= set(names)


def test_telegram_is_optional_when_the_dashboard_is_on(monkeypatch):
    monkeypatch.setattr(preflight.settings, "telegram_bot_token", "")
    monkeypatch.setattr(preflight.settings, "telegram_approver_chat_ids", "")
    monkeypatch.setattr(preflight.settings, "dashboard_password", "dummy")
    assert "dashboard only" in preflight._telegram()
    monkeypatch.setattr(preflight.settings, "dashboard_password", "")
    with pytest.raises(RuntimeError):
        preflight._telegram()
    monkeypatch.setattr(preflight.settings, "telegram_bot_token", "dummy-token")
    with pytest.raises(RuntimeError, match="approver"):
        preflight._telegram()
    monkeypatch.setattr(preflight.settings, "telegram_approver_chat_ids", "1,2")
    assert preflight._telegram() == "2 chat id(s)"
