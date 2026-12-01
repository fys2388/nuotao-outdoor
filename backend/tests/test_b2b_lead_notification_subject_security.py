"""M2.5.5 security: notify_new_lead must sanitize the visitor-controlled
company_name before it reaches the SMTP Subject header (header-injection fix).

This module is intentionally standalone (no tests/conftest.py fixture, no real
database) so it can run under pytest even where the shared conftest has
environment dependency conflicts. It builds a fake lead + fake db session and
stubs the email service + event service to observe the Subject header only.

Test coverage matrix (each scenario has explicit assertions):
  CRLF injection    -> assert no \r or \n in Subject
  C0 controls (NUL, TAB, DEL) -> assert stripped from Subject
  C1 controls (U+0085, U+009B) -> assert stripped from Subject
  Unicode preservation -> assert Chinese/Café survive in Subject
  Length cap       -> assert full Subject (incl. prefix) <= 120 chars
  None input       -> assert no crash, empty company in Subject
  DB value unchanged -> assert lead.company_name == original
"""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services import b2b_lead_notification as notif


def _fake_lead(company_name: str | None) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        workspace_id=uuid4(),
        reference_number="LD-TEST-0001",
        company_name=company_name,
        country="United States",
        business_type="retailer",
        notify_attempts=0,
    )


class _FakeEmailService:
    def __init__(self):
        self.calls = []

    async def send_email(self, **kwargs):
        self.calls.append(kwargs)
        return {"success": True, "to": kwargs.get("to_email")}


class _FakeDb:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def commit(self):
        return None

    async def refresh(self, *args, **kwargs):
        return None


def _patch_env(monkeypatch):
    """Monkeypatch email service + event service + settings for isolated test."""
    fake = _FakeEmailService()
    import app.services.email_service as email_mod

    monkeypatch.setattr(email_mod, "get_email_service", lambda: fake)

    async def _no_event(*args, **kwargs):
        return None

    monkeypatch.setattr(notif.event_service, "create_event", _no_event)
    monkeypatch.setattr(notif.settings, "b2b_lead_notify_emails", "owner@nuotaooutdoor.com")
    return fake


async def _invoke_subject(monkeypatch, company_name: str | None) -> tuple[str, SimpleNamespace]:
    """Run notify_new_lead with given company_name, return (subject, lead)."""
    fake = _patch_env(monkeypatch)
    lead = _fake_lead(company_name)
    await notif.notify_new_lead(_FakeDb(), lead)
    return fake.calls[0]["subject"], lead


# ---------------------------------------------------------------------------
# 1. CRLF injection: no CR/LF in Subject
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_subject_crlf_injection_neutralized(monkeypatch):
    malicious = "Acme\r\nBcc: attacker@evil.com"
    subject, lead = await _invoke_subject(monkeypatch, malicious)
    assert "\r" not in subject
    assert "\n" not in subject
    # DB value unchanged
    assert lead.company_name == malicious


# ---------------------------------------------------------------------------
# 2. C0 control chars (NUL, TAB, DEL, etc.) stripped
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_subject_c0_controls_stripped(monkeypatch):
    malicious = "A\0cme\tCo\x7fLLC"
    subject, _ = await _invoke_subject(monkeypatch, malicious)
    assert "\x00" not in subject  # NUL
    assert "\t" not in subject  # TAB
    assert "\x7f" not in subject  # DEL
    # Legit text preserved
    assert "Acme" in subject or "CoLLC" in subject


# ---------------------------------------------------------------------------
# 3. C1 control chars (U+0085 NEL, U+009B) stripped
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_subject_c1_controls_stripped(monkeypatch):
    # U+0085 (NEL) and U+009B are C1 controls that can break header parsing
    malicious = "Firm\u0085Name\u009bInc"
    subject, _ = await _invoke_subject(monkeypatch, malicious)
    assert "\u0085" not in subject
    assert "\u009b" not in subject
    # Legit text preserved
    assert "Firm" in subject
    assert "Name" in subject
    assert "Inc" in subject


# ---------------------------------------------------------------------------
# 4. Unicode preservation (Chinese, Café, etc.)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_subject_unicode_preserved(monkeypatch):
    company = "Café 户外科技 GmbH"
    subject, _ = await _invoke_subject(monkeypatch, company)
    assert "Café" in subject
    assert "户外科技" in subject
    assert "GmbH" in subject


# ---------------------------------------------------------------------------
# 5. Length cap: full Subject (incl. prefix) must be <= 120 chars
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_subject_length_capped_at_120(monkeypatch):
    # 200-char company name; prefix adds ~35 chars; total must be <= 120
    long_name = "X" * 200
    subject, _ = await _invoke_subject(monkeypatch, long_name)
    assert len(subject) <= 120
    # The "X" run is truncated
    assert "X" * 100 not in subject  # 200 X's won't survive a 120-char cap


# ---------------------------------------------------------------------------
# 6. None input: no crash, safe empty company in Subject
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_subject_none_input_safe(monkeypatch):
    subject, _ = await _invoke_subject(monkeypatch, None)
    assert subject is not None
    assert len(subject) > 0  # prefix still present
    # No "None" string leaked into Subject
    assert "None" not in subject


# ---------------------------------------------------------------------------
# 7. DB value unchanged after sanitization
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_subject_db_value_unchanged(monkeypatch):
    malicious = "Acme\r\nBcc: attacker@evil.com\x00\t\u0085"
    original = malicious
    _, lead = await _invoke_subject(monkeypatch, malicious)
    assert lead.company_name == original
