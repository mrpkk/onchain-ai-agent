#!/usr/bin/env python3
"""Ночная проверка пути возврата: e2e на anvil должен ПРОЙТИ, а не «пропуститься».

Почему отдельный скрипт. `pytest -m slow` без anvil/артефактов делает skip, и это выглядит как успех.
Здесь skip — провал (REQUIRE_E2E=1), чтобы «возврат сломан» нельзя было не заметить.

    python3 scripts/check_refund_path.py           # прогон, код 0/1
    python3 scripts/check_refund_path.py --json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "backend" / "venv" / "bin" / "python"
TEST = "backend/tests/test_escrow_refund_e2e.py"


def run(timeout: int = 600) -> dict:
    python = str(PY) if PY.is_file() else sys.executable
    env = {"REQUIRE_E2E": "1", "PATH": "/usr/bin:/bin:/usr/local/bin",
           "HOME": str(Path.home())}
    proc = subprocess.run([python, "-m", "pytest", "-m", "slow", TEST, "-q", "--no-header"],
                          cwd=ROOT, env={**__import__("os").environ, **env},
                          capture_output=True, text=True, timeout=timeout)
    tail = (proc.stdout + proc.stderr).strip().splitlines()[-3:]
    return {"ok": proc.returncode == 0, "code": proc.returncode, "tail": tail}


def notify_failure(detail: str) -> tuple[bool, str]:
    """Провал ночного прогона должен дойти до владельца, а не остаться в journalctl.

    Токен и прокси берём из ~/.env; без них честно говорим «не отправлено», а не делаем вид.
    """
    import os
    import urllib.parse

    env = {}
    try:
        for line in (Path.home() / ".env").read_text(encoding="utf-8", errors="ignore").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    token = env.get("TG_TOKEN") or env.get("NIVRITTI_TG_TOKEN")
    chat = env.get("TG_CHAT") or env.get("TG_USER_ID") or "330822359"
    proxy = (env.get("TG_PROXY") or "").replace("socks5h://", "")
    if not token:
        return False, "нет TG токена в ~/.env"
    text = ("🔴 KARTA: ночная проверка возврата провалилась. " + detail[:300]
            + " · repair: backend/venv/bin/python scripts/check_refund_path.py")
    cmd = ["curl", "-s", "--max-time", "25"]
    if proxy:
        cmd += ["--socks5-hostname", proxy]
    cmd += [f"https://api.telegram.org/bot{token}/sendMessage",
            "-d", f"chat_id={chat}", "--data-urlencode", f"text={text}"]
    out = subprocess.run(cmd, capture_output=True, text=True).stdout
    return ('"ok":true' in out.replace(" ", "")), out[:120]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    res = run()
    if a.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print("возврат на anvil:", "ok" if res["ok"] else "ПРОВАЛ")
    if not res["ok"] and not a.json:
        sent, why = notify_failure(" | ".join(res["tail"])[:300])
        print("  алерт:", "отправлен" if sent else f"не отправлен ({why})")
        for line in res["tail"]:
            print(" ", line)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
