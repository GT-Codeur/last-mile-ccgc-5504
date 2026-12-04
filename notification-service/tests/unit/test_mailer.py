"""Unit tests of app/mailer.py. This file does not use `client`, so the REAL send_email runs
(only smtplib.SMTP is replaced by a mock)."""
from unittest.mock import MagicMock

import pytest

from app import mailer


@pytest.fixture
def smtp(monkeypatch):
    """Returns (SMTP class mock, connected server mock)."""
    smtp_class = MagicMock()
    monkeypatch.setattr(mailer.smtplib, "SMTP", smtp_class)
    return smtp_class, smtp_class.return_value.__enter__.return_value


def test_builds_and_sends_the_message(smtp):
    smtp_class, server = smtp
    mailer.send_email("bob@example.com", "Subj", "Body text")
    smtp_class.assert_called_once_with(mailer.SMTP_HOST, mailer.SMTP_PORT, timeout=5)
    msg = server.send_message.call_args.args[0]
    assert msg["From"] == mailer.SMTP_FROM
    assert msg["To"] == "bob@example.com"
    assert msg["Subject"] == "Subj"
    assert msg.get_content().strip() == "Body text"


def test_no_tls_and_no_login_without_credentials(smtp, monkeypatch):
    _, server = smtp
    monkeypatch.setattr(mailer, "SMTP_USER", "")
    mailer.send_email("bob@example.com", "Subj", "Body")
    server.starttls.assert_not_called()
    server.login.assert_not_called()


def test_tls_then_login_when_credentials_are_set(smtp, monkeypatch):
    _, server = smtp
    monkeypatch.setattr(mailer, "SMTP_USER", "user")
    monkeypatch.setattr(mailer, "SMTP_PASSWORD", "secret")
    mailer.send_email("bob@example.com", "Subj", "Body")
    server.starttls.assert_called_once()
    server.login.assert_called_once_with("user", "secret")
    # TLS must be started BEFORE the password is sent
    calls = [c[0] for c in server.method_calls]
    assert calls.index("starttls") < calls.index("login") < calls.index("send_message")


def test_smtp_errors_are_raised_to_the_caller(smtp):
    """main.py relies on this to record the notification as FAILED."""
    _, server = smtp
    server.send_message.side_effect = OSError("connection refused")
    with pytest.raises(OSError):
        mailer.send_email("bob@example.com", "Subj", "Body")
