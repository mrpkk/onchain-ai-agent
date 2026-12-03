"""Живой цикл эскроу на anvil: release / dispute+resolve / refund / два отказа.

03.12.2026: HTTP-слой проверялся моками, а реальная цепь — только руками скриптом. Тест запускает
`scripts/escrow_anvil_flow.py` (поднимает anvil, деплоит контракты) и требует успешного исхода: возврат
и отказ действительно происходят в контракте, а не в Python-обёртке.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "escrow_anvil_flow.py"
ANVIL = shutil.which("anvil") or str(Path.home() / ".foundry" / "bin" / "anvil")

pytestmark = pytest.mark.skipif(not Path(ANVIL).exists(), reason="anvil не установлен")


def test_escrow_cycle_on_anvil():
    proc = subprocess.run([str(Path.home() / ".foundry" / "bin" / "python3") if False else "python3",
                           str(SCRIPT)], cwd=ROOT, capture_output=True, text=True, timeout=600,
                          env={**__import__("os").environ, "PATH": f"{Path.home()}/.foundry/bin:" + __import__("os").environ.get("PATH", "")})
    output = (proc.stdout or "") + (proc.stderr or "")
    assert "УСПЕХ" in output, output[-800:]
    for marker in ("release", "refund", "отказ"):
        assert marker in output, f"в выводе нет шага {marker}"


def test_refund_after_release_is_refused_in_contract():
    """Отказ должен приходить из контракта (ContractCustomError), а не из проверки в Python."""
    proc = subprocess.run(["python3", str(SCRIPT)], cwd=ROOT, capture_output=True, text=True, timeout=600,
                          env={**__import__("os").environ, "PATH": f"{Path.home()}/.foundry/bin:" + __import__("os").environ.get("PATH", "")})
    assert "ContractCustomError" in (proc.stdout + proc.stderr)
