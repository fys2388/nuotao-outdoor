"""M2.5.5 security: notify_new_lead must sanitize the visitor-controlled
company_name before it reaches the SMTP Subject header (header-injection fix).

This module is intentionally standalone (no tests/conftest.py fixture, no real
database) so it can run under pytest even where the shared conftest has
environment dependency conflicts. It builds a fake lead + fake db session and
stubs the email service + event service to observe the Subject header only.
"""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services import b2b_lead_notification as notif


def _fake_lead(company_name: str) -> SimpleNamespace:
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


@pytest.mark.asyncio
async def test_subject_injection_is_neutralized(monkeypatch):
    monkeypatch.setattr(notif.settings, "b2b_lead_notify_emails", "owner@nuotaooutdoor.com")
    fake = _FakeEmailService()

    import app.services.email_service as email_mod

    monkeypatch.setattr(email_mod, "get_email_service", lambda: fake)

    # event_service.create_event must not run against a real db in this test.
    async def _no_event(*args, **kwargs):
        return None

    monkeypatch.setattr(notif.event_service, "create_event", _no_event)

    malicious = "Acme\r\nBcc: attacker@evil.com"
    lead = _fake_lead(malicious)
    await notif.notify_new_lead(_FakeDb(), lead)

    subject = fake.calls[0]["subject"]
    # Security boundary: no CR/LF in the header means an attacker cannot inject
    # a forged Bcc/Cc/To header line. Any remaining "Bcc:"/"attacker@evil.com"
    # text is inert body text within a single header value — it cannot direct
    # the email to the attacker. The core invariant is: no CRLF in the header.
    assert "\r" not in subject
    assert "\n" not in subject
    # The stored DB company_name is never mutated by the sanitize step.
    assert lead.company_name == malicious
