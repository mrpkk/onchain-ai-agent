"""Runbook, до которого нельзя дойти из README, в инциденте не существует.

03.12.2026: `docs/REFUND-RUNBOOK.md` и `docs/INCIDENT-RUNBOOK.md` были покрыты тестами, но в README их не было
вовсе — 0 упоминаний. Человек с упавшим агентом читает README, а не ищет файлы в docs/.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text(encoding="utf-8")


def test_readme_links_both_runbooks():
    for name in ("docs/REFUND-RUNBOOK.md", "docs/INCIDENT-RUNBOOK.md"):
        assert name in README, f"в README нет ссылки на {name}"


def test_linked_runbooks_exist():
    for name in re.findall(r"docs/[A-Za-z0-9_.\-]+\.md", README):
        assert (ROOT / name).is_file(), f"README ссылается на несуществующий {name}"


def test_runbooks_say_when_to_open_them():
    """Ссылка без «когда» бесполезна: в панике не читают оглавление."""
    for name, needle in (("REFUND-RUNBOOK.md", "возврат"), ("INCIDENT-RUNBOOK.md", "инцидент")):
        text = (ROOT / "docs" / name).read_text(encoding="utf-8").lower()
        assert needle in text
    refund_line = next(l for l in README.splitlines() if "REFUND-RUNBOOK.md" in l)
    incident_line = next(l for l in README.splitlines() if "INCIDENT-RUNBOOK.md" in l)
    assert "возврат" in refund_line.lower() and "инцидент" in incident_line.lower()
