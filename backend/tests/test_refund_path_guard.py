"""Сторож пути возврата: skip не должен выглядеть успехом, а скрипт — врать."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("crp", ROOT / "scripts" / "check_refund_path.py")
crp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(crp)


def test_require_e2e_turns_skip_into_failure(monkeypatch):
    """В ночном прогоне отсутствие anvil — провал, а не «ok (skipped)»."""
    monkeypatch.setenv("REQUIRE_E2E", "1")
    spec = importlib.util.spec_from_file_location(
        "e2e_guard", ROOT / "backend" / "tests" / "test_escrow_refund_e2e.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        mod._skip_or_fail(["anvil не установлен"])
        assert False, "ожидали провал при REQUIRE_E2E=1"
    except BaseException as exc:  # pytest.fail поднимает Failed
        assert "невозможен" in str(exc)


def test_script_sets_require_e2e(monkeypatch):
    seen = {}

    class Proc:
        returncode = 0
        stdout = "1 passed"
        stderr = ""

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        seen["env"] = kw.get("env", {})
        return Proc()

    monkeypatch.setattr(crp.subprocess, "run", fake_run)
    res = crp.run(timeout=5)
    assert res["ok"] is True
    assert seen["env"].get("REQUIRE_E2E") == "1"
    assert any("test_escrow_refund_e2e.py" in str(a) for a in seen["cmd"])


def test_failure_alert_is_sent_and_not_silent(monkeypatch, tmp_path):
    """Провал ночной проверки должен уходить в Telegram, а не только в journalctl."""
    env = tmp_path / ".env"
    env.write_text("TG_TOKEN=1:abc\nTG_USER_ID=42\n", encoding="utf-8")
    monkeypatch.setattr(crp.Path, "home", staticmethod(lambda: tmp_path))
    seen = {}

    class R:
        returncode = 0
        stdout = '{"ok":true,"result":{}}'
        stderr = ""

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return R()

    monkeypatch.setattr(crp.subprocess, "run", fake_run)
    ok, why = crp.notify_failure("1 failed")
    assert ok, why
    joined = " ".join(seen["cmd"])
    assert "sendMessage" in joined and "42" in joined


def test_no_token_is_reported_honestly(monkeypatch, tmp_path):
    monkeypatch.setattr(crp.Path, "home", staticmethod(lambda: tmp_path))
    ok, why = crp.notify_failure("x")
    assert ok is False and "нет TG токена" in why


def test_timer_is_daily_and_persistent():
    deploy = Path(__file__).resolve().parents[2] / "deploy"
    timer = (deploy / "karta-refund-check.timer").read_text(encoding="utf-8")
    assert "OnCalendar=*-*-* 04:30" in timer and "Persistent=true" in timer
    service = (deploy / "karta-refund-check.service").read_text(encoding="utf-8")
    assert "check_refund_path.py" in service and "venv/bin/python" in service


def test_night_timer_fails_instead_of_skipping():
    """29.11.2026: юнит запускал e2e без REQUIRE_E2E — при недоступном anvil проверка «проходила»."""
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2]
    unit = (root / "deploy" / "karta-refund-check.service").read_text(encoding="utf-8")
    assert "Environment=REQUIRE_E2E=1" in unit, "e2e должен падать, а не пропускаться"
