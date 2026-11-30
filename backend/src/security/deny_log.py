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
    rotate_if_needed(target)
    # 30.11.2026: журнал можно было переписать, и «доказательство отказа» ничего не доказывало.
    # Каждая запись ссылается на хеш предыдущей: выпадение или правка строки ломает цепочку.
    record["prev"] = _last_hash(target)
    record["hash"] = _entry_hash(record)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass  # отказ важнее, чем запись о нём; но молча терять не должны — тест ловит запись
    return record


def _entry_hash(record: dict) -> str:
    import hashlib
    body = {k: v for k, v in record.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _last_hash(path: Path) -> str:
    """Хеш последней записи — начало цепочки; пустой файл даёт нули."""
    try:
        lines = [ln for ln in path.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()]
    except OSError:
        return "0" * 64
    for line in reversed(lines):
        try:
            return str(json.loads(line).get("hash") or "0" * 64)
        except ValueError:
            continue
    return "0" * 64


#: После этого размера журнал уходит в архив. Ротация без переноса хеша разорвала бы цепочку —
#: поэтому новый файл начинается записью-маркером «carry» с prev прошлого файла.
MAX_BYTES = 5 * 1024 * 1024


def rotate_if_needed(path: Path | None = None, max_bytes: int = MAX_BYTES) -> Path | None:
    """Увести журнал в `<файл>.1` и начать новый с продолжением цепочки. Возвращает архив или None."""
    target = path or deny_log_path()
    try:
        if not target.exists() or target.stat().st_size < max_bytes:
            return None
    except OSError:
        return None
    archive = target.with_suffix(target.suffix + ".1")
    try:
        if archive.exists():
            archive.unlink()
        target.rename(archive)
        carry = {"ts": int(time.time()), "type": "carry", "action": "", "rules": [],
                 "reason": f"продолжение после {archive.name}", "params": {}, "actor": None,
                 "prev": _last_hash(archive)}
        carry["hash"] = _entry_hash(carry)
        target.write_text(json.dumps(carry, ensure_ascii=False) + "\n", encoding="utf-8")
        return archive
    except OSError:
        return None


def verify_chain(path: Path | None = None) -> dict:
    """Проверить целостность журнала: каждая запись ссылается на предыдущую и хеш сходится."""
    target = path or deny_log_path()
    if not target.exists():
        return {"ok": True, "entries": 0, "broken_at": None}
    prev = "0" * 64
    count = 0
    legacy = 0
    lines = [ln for ln in target.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()]
    for line in lines:
        count += 1
        try:
            row = json.loads(line)
        except ValueError:
            return {"ok": False, "entries": count, "broken_at": count, "why": "не JSON"}
        # Файл после ротации начинается с записи «carry»: она ссылается на хеш предыдущего файла,
        # и с этого хеша проверка продолжается, а не начинается с нулей.
        if count == 1 and row.get("type") == "carry":
            prev = str(row.get("prev") or "0" * 64)
        # Записи до 30.11.2026 писались без цепочки: они не «сломаны», но и не доказывают
        # целостность — считаем их отдельно, а не выдаём за разрыв.
        if "hash" not in row:
            legacy += 1
            prev = "0" * 64
            continue
        if row.get("prev") != prev:
            return {"ok": False, "entries": count, "broken_at": count, "why": "разрыв цепочки"}
        if row.get("hash") != _entry_hash(row):
            return {"ok": False, "entries": count, "broken_at": count, "why": "хеш не сходится"}
        prev = row["hash"]
    return {"ok": True, "entries": count, "broken_at": None, "legacy": legacy}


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
