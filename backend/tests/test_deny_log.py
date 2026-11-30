"""Отказ политики должен оставлять след: 403 без записи — недоказуемый отказ.

29.11.2026: эндпоинт отвечал 403 с кодом и правилами, но через месяц объяснить
«почему агенту отказали» было нечем.
"""
from __future__ import annotations

import json

import pytest

from src.security.deny_log import log_deny, read_denies


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from src.api import main as main_module
    from src.db import database

    database.reset_engine()
    with TestClient(main_module.app) as test_client:
        yield test_client


def test_deny_is_written_with_rules_and_reason(tmp_path):
    path = tmp_path / "deny.jsonl"
    log_deny("escrow.create", ["KILL_SWITCH", "PAYEE_NOT_ALLOWED"],
             "payee is not in the allowlist", {"payee": "0xbad", "amount_wei": "1000"},
             actor="alice", path=path)
    rows = read_denies(path)
    assert len(rows) == 1
    assert rows[0]["action"] == "escrow.create"
    assert rows[0]["rules"] == ["KILL_SWITCH", "PAYEE_NOT_ALLOWED"]
    assert "allowlist" in rows[0]["reason"]
    assert rows[0]["actor"] == "alice"


def test_secrets_are_redacted_in_params(tmp_path):
    path = tmp_path / "deny.jsonl"
    log_deny("wallet.send", [], "denied", {"private_key": "0xdeadbeef", "amount": 5,
                                           "api_key": "k", "nested": {"a": 1}}, path=path)
    params = read_denies(path)[0]["params"]
    assert params["private_key"] == "[redacted]"
    assert params["api_key"] == "[redacted]"
    assert params["amount"] == 5
    assert isinstance(params["nested"], str)


def test_write_failure_does_not_raise(tmp_path):
    """Журнал не должен превращать отказ в 500 — но и терять запись незаметно нельзя."""
    log_deny("x", [], "y", {}, path=tmp_path / "no" / "such" / "dir" / "f.jsonl")


def test_http_deny_is_logged(tmp_path, monkeypatch, client):
    """Сквозной: POST с заблокированным получателем → 403 и запись в журнале."""
    monkeypatch.setenv("KARTA_DENY_LOG", str(tmp_path / "deny.jsonl"))
    client.post("/api/v1/auth/register", json={"username": "deny-log", "password": "deny-pass-123"})
    token = client.post("/api/v1/auth/token",
                        json={"username": "deny-log", "password": "deny-pass-123"}).json()["access_token"]
    bad = "0x" + "b" * 40
    policy = {"version": 1,
              "limits": {"per_tx_eth": 1.0, "daily_eth": 2.0,
                         "velocity": {"window_min": 10, "max_tx": 3},
                         "gas_gwei_cap": 60, "slippage_bps_max": 50},
              "allow": {"actions": ["escrow_create"], "chains": [1, 137, 8453, 11155111, 31337]},
              "deny": {"actions": [], "addresses": [bad]}}
    monkeypatch.setenv("KARTA_ESCROW_POLICY_JSON", json.dumps(policy))
    r = client.post("/api/v1/escrow", json={"payee": bad, "amount_wei": "1000"},
                    headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403, r.text
    rows = read_denies(tmp_path / "deny.jsonl")
    assert rows, "отказ должен быть записан"
    assert rows[-1]["action"]


def test_chain_detects_edited_entry(tmp_path):
    """Журнал отказов нельзя незаметно переписать: правка ломает цепочку хешей."""
    from src.security.deny_log import verify_chain

    path = tmp_path / "deny.jsonl"
    log_deny("escrow.create", ["KILL_SWITCH"], "denied", {"payee": "0xbad"}, path=path)
    log_deny("wallet.send", ["LIMIT"], "over limit", {"amount": 10}, path=path)
    assert verify_chain(path)["ok"] is True

    lines = path.read_text(encoding="utf-8").splitlines()
    lines[0] = lines[0].replace("denied", "allowed")  # подмена причины
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    res = verify_chain(path)
    assert res["ok"] is False and res["broken_at"] == 1


def test_chain_detects_removed_entry(tmp_path):
    from src.security.deny_log import verify_chain

    path = tmp_path / "deny.jsonl"
    log_deny("a", [], "one", {}, path=path)
    log_deny("b", [], "two", {}, path=path)
    log_deny("c", [], "three", {}, path=path)
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join([lines[0], lines[2]]) + "\n", encoding="utf-8")
    assert verify_chain(path)["ok"] is False


def test_empty_or_missing_log_verifies(tmp_path):
    from src.security.deny_log import verify_chain

    assert verify_chain(tmp_path / "none.jsonl")["ok"] is True


def test_legacy_entries_are_counted_not_called_broken(tmp_path):
    """Записи до цепочки — не подделка: их считаем отдельно, а не «разрывом»."""
    import json

    from src.security.deny_log import verify_chain

    path = tmp_path / "legacy.jsonl"
    path.write_text(json.dumps({"ts": 1, "action": "old", "reason": "before chain"}) + "\n",
                    encoding="utf-8")
    log_deny("new", [], "after chain", {}, path=path)
    res = verify_chain(path)
    assert res["ok"] is True and res["legacy"] == 1 and res["entries"] == 2


def test_rotation_keeps_the_chain_across_files(tmp_path):
    """Ротация без переноса хеша разорвала бы доказательство — проверяем сквозную цепочку."""
    import json

    from src.security.deny_log import rotate_if_needed

    path = tmp_path / "deny.jsonl"
    log_deny("a", [], "one", {}, path=path)
    log_deny("b", [], "two", {}, path=path)
    last_hash_before = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])["hash"]

    archive = rotate_if_needed(path, max_bytes=1)
    assert archive is not None and archive.exists()
    first_new = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert first_new["type"] == "carry" and first_new["prev"] == last_hash_before

    log_deny("c", [], "three", {}, path=path)
    # цепочка в новом файле начинается с carry и продолжается без разрыва
    from src.security.deny_log import verify_chain

    assert verify_chain(path)["ok"] is True


def test_rotation_does_nothing_below_threshold(tmp_path):
    from src.security.deny_log import rotate_if_needed

    path = tmp_path / "deny.jsonl"
    log_deny("a", [], "one", {}, path=path)
    assert rotate_if_needed(path, max_bytes=10_000_000) is None


def test_archive_tampering_is_detected(tmp_path):
    import json

    from src.security.deny_log import rotate_if_needed, verify_chain

    path = tmp_path / "deny.jsonl"
    log_deny("a", [], "allowed by mistake", {}, path=path)
    archive = rotate_if_needed(path, max_bytes=1)
    rows = archive.read_text(encoding="utf-8").splitlines()
    rows[0] = rows[0].replace("allowed by mistake", "denied")
    archive.write_text("\n".join(rows) + "\n", encoding="utf-8")
    assert verify_chain(archive)["ok"] is False, "правка в архиве должна ломать цепочку"


def test_refusal_receipt_is_signed_and_verifiable():
    """403 несёт подписанную квитанцию отказа: её можно проверить офлайн и предъявить позже."""
    from src.security.evidence import sign_payload, verify_payload

    refusal = {"kind": "refusal", "action": "escrow.create", "rules": ["KILL_SWITCH"],
               "reason": "blocked", "params": {"payee": "0xbad"}, "issued_at": 1}
    signed = {**refusal, **sign_payload(refusal)}
    assert signed["signature"] and signed["public_key"]
    assert verify_payload(signed) is True

    tampered = {**signed, "rules": ["ALLOW_ALL"]}
    assert verify_payload(tampered) is False, "подмена правил должна ломать подпись"
