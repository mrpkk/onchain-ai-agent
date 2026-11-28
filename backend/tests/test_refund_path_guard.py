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
