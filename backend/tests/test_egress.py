"""Egress-контроль KARTA (E09/E10): default-deny, allowlist и https-only."""

import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from src.security.envelope import (  # noqa: E402
    Envelope, EgressRequest, evaluate_egress, split_egress_target,
)

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def _env(**kw) -> Envelope:
    base = dict(budget_total=Decimal("50"), per_call_max=Decimal("0.05"),
                calls_max=20, allowlist=("api.example.com",),
                expires_at=NOW + timedelta(days=1),
                egress_allowlist=("api.example.com",))
    base.update(kw)
    return Envelope(**base)


def test_split_egress_target_handles_url_and_bare_host():
    assert split_egress_target("https://API.Example.com/v1/pay?x=1") == ("https", "api.example.com")
    assert split_egress_target("api.example.com") == ("https", "api.example.com")
    assert split_egress_target("http://hooks.example.com/x") == ("http", "hooks.example.com")


def test_egress_default_deny_when_allowlist_empty():
    verdict = evaluate_egress(_env(egress_allowlist=()), EgressRequest("https://api.example.com", NOW))
    assert (verdict.verdict, verdict.rule) == ("BLOCK", "E09")
    assert verdict.reason == "egress_allowlist_empty"


def test_egress_allowed_domain_and_subdomain():
    ok = evaluate_egress(_env(), EgressRequest("https://api.example.com/v1", NOW))
    assert (ok.verdict, ok.rule) == ("ALLOW", "E00")
    sub = evaluate_egress(_env(egress_allowlist=("example.com",)),
                          EgressRequest("https://sub.example.com", NOW))
    assert sub.verdict == "ALLOW"


def test_egress_unknown_or_lookalike_host_is_blocked():
    for target in ("https://evil.example.org", "https://api.example.com.evil.test",
                   "https://notexample.com"):
        v = evaluate_egress(_env(), EgressRequest(target, NOW))
        assert (v.verdict, v.rule) == ("BLOCK", "E09"), target


def test_egress_http_blocked_unless_opted_in():
    v = evaluate_egress(_env(), EgressRequest("http://api.example.com/pay", NOW))
    assert (v.verdict, v.rule) == ("BLOCK", "E10")
    ok = evaluate_egress(_env(allow_insecure_egress=True), EgressRequest("http://api.example.com", NOW))
    assert ok.verdict == "ALLOW"


def test_egress_expired_envelope_is_e01():
    env = _env(expires_at=NOW - timedelta(seconds=1))
    v = evaluate_egress(env, EgressRequest("https://api.example.com", NOW))
    assert (v.verdict, v.rule) == ("BLOCK", "E01")


def test_check_egress_payload_is_stateless_and_reports_allowlist():
    from src.demo.spend_mcp import check_egress_payload

    result = check_egress_payload(
        envelope={"budget_total": "1", "per_call_max": "0.01", "calls_max": 1,
                  "egress_allowlist": ["api.example.com"]},
        target="https://api.example.com/x", now=NOW)
    assert result["verdict"] == "ALLOW"
    assert result["rule"] == "E00"
    assert result["egress_allowlist"] == ["api.example.com"]
    assert result["stateless"] is True
