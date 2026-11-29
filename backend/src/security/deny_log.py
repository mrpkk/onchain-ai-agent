"""Журнал отказов политики: отказ без следа невозможно доказать.

29.11.2026: эндпоинт возвращал 403 с кодом и правилами, но нигде не оставался след.
Через месяц на вопрос «почему агенту отказали 14-го числа» ответить было нечем —
и клиенту, и нам. Пишем строку в JSONL рядом с состоянием: время, действие,
сработавшие правила, причина и параметры без секретов.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

#: Путь по умолчанию — рядом с данными сервиса. Переменная читается при каждом вызове:
#: значение, зафиксированное на импорте, не даёт тестам подменить файл и проверять запись.
DEFAULT_LOG = Path(__file__).resolve().parents[2] / "data" / "deny-log.jsonl"


def deny_log_path() -> Path:
    return Path(os.getenv("KARTA_DENY_LOG") or DEFAULT_LOG)

SECRET_KEYS = ("private_key", "privatekey", "secret", "password", "mnemonic", "api_key", "apikey")


def _clean(params: dict | None) -> dict:
    out = {}
    for key, value in (params or {}).items():
        if any(s in str(key).lower() for s in SECRET_KEYS):
            out[key] = "[redacted]"
        elif isinstance(value, (str, int, float, bool)) or value is None:
            out[key] = value
        else:
            out[key] = str(value)[:200]
    return out


def log_deny(action: str, rules: list[str] | None, reason: str, params: dict | None = None,
             actor: str | None = None, path: Path | None = None) -> dict:
    """Записать отказ. Возвращает запись; ошибка записи не должна ронять ответ клиенту."""
    record = {"ts": int(time.time()), "action": action, "rules": list(rules or []),
              "reason": (reason or "")[:300], "params": _clean(params), "actor": actor}
    target = path or deny_log_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass  # отказ важнее, чем запись о нём; но молча терять не должны — тест ловит запись
    return record


def read_denies(path: Path | None = None, limit: int = 100) -> list[dict]:
    target = path or deny_log_path()
    if not target.exists():
        return []
    rows = []
    for line in target.read_text(encoding="utf-8", errors="ignore").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows[-limit:]
