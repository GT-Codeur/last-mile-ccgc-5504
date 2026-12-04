import time

import pytest
import requests
from testcontainers.core.container import DockerContainer
from testcontainers.redis import RedisContainer

from app import mailer


@pytest.fixture(scope="session")
def redis_container():
    # Same image as docker-compose.yml. Started ONCE per test run.
    with RedisContainer("redis:7-alpine") as r:
        yield r


@pytest.fixture
def redis_conn(redis_container):
    conn = redis_container.get_client(decode_responses=True)
    conn.flushdb()  # every test starts with an empty Redis
    yield conn
    conn.close()


@pytest.fixture(scope="session")
def mailpit():
    """A real SMTP server (port 1025) with an inbox API (port 8025), like in Docker Compose."""
    with DockerContainer("axllent/mailpit:latest").with_exposed_ports(1025, 8025) as c:
        api = f"http://{c.get_container_host_ip()}:{c.get_exposed_port(8025)}/api/v1"
        for _ in range(60):  # wait until Mailpit answers
            try:
                if requests.get(f"{api}/messages", timeout=1).ok:
                    break
            except requests.RequestException:
                pass
            time.sleep(0.5)
        else:
            pytest.fail("Mailpit did not start")
        yield c


@pytest.fixture
def outbox(monkeypatch, mailpit):
    """Points the mailer at Mailpit and returns the inbox API URL (empty inbox for every test)."""
    host = mailpit.get_container_host_ip()
    monkeypatch.setattr(mailer, "SMTP_HOST", host)
    monkeypatch.setattr(mailer, "SMTP_PORT", int(mailpit.get_exposed_port(1025)))
    api = f"http://{host}:{mailpit.get_exposed_port(8025)}/api/v1"
    requests.delete(f"{api}/messages", timeout=5)
    return api


@pytest.fixture
def inbox(outbox):
    """Returns the messages Mailpit received for one address (waits a little: delivery is fast but not instant)."""
    def _inbox(address, expected=1, timeout=5):
        deadline = time.time() + timeout
        while True:
            r = requests.get(f"{outbox}/search", params={"query": f"to:{address}"}, timeout=5)
            messages = r.json()["messages"]
            if len(messages) >= expected or time.time() > deadline:
                return messages
            time.sleep(0.2)

    return _inbox
