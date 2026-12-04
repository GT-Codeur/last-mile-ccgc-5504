import fakeredis
import pytest

from app import main


@pytest.fixture
def redis_server():
    # A fresh, isolated in-memory Redis for every test.
    # Set `redis_server.connected = False` to simulate Redis going down.
    return fakeredis.FakeServer()


@pytest.fixture
def redis_conn(redis_server):
    return fakeredis.FakeRedis(server=redis_server, decode_responses=True)


@pytest.fixture
def outbox(monkeypatch):
    """Emails are recorded as (recipient, subject, body) instead of being sent."""
    sent = []
    monkeypatch.setattr(main.mailer, "send_email", lambda to, subject, body: sent.append((to, subject, body)))
    return sent
