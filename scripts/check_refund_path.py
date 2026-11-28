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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    res = run()
    if a.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print("возврат на anvil:", "ok" if res["ok"] else "ПРОВАЛ")
        for line in res["tail"]:
            print(" ", line)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
