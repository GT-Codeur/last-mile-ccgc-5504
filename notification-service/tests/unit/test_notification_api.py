"""Unit tests of the Notification Service API (fakeredis + recorded emails)."""
from datetime import datetime

import pytest

from app import main


# ---------- Health ----------
def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "service": "notification-service"}


def test_ready(client):
    assert client.get("/ready").json() == {"status": "ready"}


def test_ready_returns_503_when_redis_is_down(client, redis_server):
    redis_server.connected = False
    assert client.get("/ready").status_code == 503


# ---------- Send ----------
def test_send_records_a_sent_notification(send, outbox):
    r = send()
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "SENT" and body["error"] is None
    assert body["recipient"] == "bob@example.com"  # normalised to lower case
    assert body["subject"] == "Parcel PCL-1234ABCD: delivered" and body["message"] == "Hello Bob"
    assert datetime.fromisoformat(body["created_at"]).tzinfo is not None  # UTC timestamp
    assert outbox == [("bob@example.com", "Parcel PCL-1234ABCD: delivered", "Hello Bob")]


def test_ids_are_sequential(send):
    assert [send().json()["id"] for _ in range(3)] == [1, 2, 3]


def test_smtp_failure_is_recorded_as_failed(send, monkeypatch):
    def smtp_down(*_):
        raise OSError("SMTP down")

    monkeypatch.setattr(main.mailer, "send_email", smtp_down)
    r = send()
    assert r.status_code == 201  # the request is accepted and kept, even if the email failed
    assert r.json()["status"] == "FAILED" and r.json()["error"] == "SMTP down"


def test_long_smtp_error_is_cut_to_500_characters(send, monkeypatch):
    def long_error(*_):
        raise RuntimeError("x" * 2000)

    monkeypatch.setattr(main.mailer, "send_email", long_error)
    assert len(send().json()["error"]) == 500


@pytest.mark.parametrize("field,value", [
    ("recipient", "not-an-email"),
    ("recipient", "a b@c.com"),
    ("recipient", "x" * 250 + "@a.com"),
    ("subject", ""),
    ("subject", "s" * 256),
    ("message", ""),
    ("message", "m" * 5001),
])
def test_invalid_payload_returns_422_and_sends_nothing(send, outbox, field, value):
    assert send(**{field: value}).status_code == 422
    assert outbox == []


@pytest.mark.parametrize("missing", ["recipient", "subject", "message"])
def test_missing_field_returns_422(client, notification_payload, missing):
    payload = {k: v for k, v in notification_payload.items() if k != missing}
    assert client.post("/notifications", json=payload).status_code == 422


def test_redis_down_returns_503(send, redis_server):
    redis_server.connected = False
    r = send()
    assert r.status_code == 503 and r.json()["detail"] == "Database not reachable"


def test_redis_down_the_email_is_still_sent_but_not_recorded(send, redis_server, outbox):
    """Documents the current design: the email goes out BEFORE Redis is written,
    so when Redis is down the customer gets the email but there is no record of it."""
    redis_server.connected = False
    assert send().status_code == 503
    assert len(outbox) == 1


# ---------- Read ----------
def test_get_one(client, send):
    created = send().json()
    r = client.get(f"/notifications/{created['id']}")
    assert r.status_code == 200 and r.json() == created


def test_unknown_notification_returns_404(client):
    r = client.get("/notifications/999")
    assert r.status_code == 404 and r.json()["detail"] == "Notification not found"


def test_non_numeric_id_returns_422(client):
    assert client.get("/notifications/abc").status_code == 422


def test_list_all_newest_first(client, send):
    for i in range(3):
        send(subject=f"s{i}")
    assert [n["subject"] for n in client.get("/notifications").json()] == ["s2", "s1", "s0"]


def test_list_by_recipient_is_case_insensitive(client, send):
    for i in range(3):
        send(subject=f"s{i}")
    send(recipient="amy@example.com", subject="for amy")
    bob = client.get("/notifications", params={"recipient": "BOB@example.com"}).json()
    assert [n["subject"] for n in bob] == ["s2", "s1", "s0"]
    amy = client.get("/notifications", params={"recipient": "amy@example.com"}).json()
    assert [n["subject"] for n in amy] == ["for amy"]


def test_list_for_unknown_recipient_is_empty(client, send):
    send()
    assert client.get("/notifications", params={"recipient": "nobody@example.com"}).json() == []


def test_pagination(client, send):
    for i in range(5):
        send(subject=f"s{i}")
    page = client.get("/notifications", params={"skip": 1, "limit": 2}).json()
    assert [n["subject"] for n in page] == ["s3", "s2"]
    # a negative skip is treated as 0
    assert len(client.get("/notifications", params={"skip": -3}).json()) == 5


def test_list_limit_is_capped_at_200(client, send):
    for _ in range(205):
        send()
    assert len(client.get("/notifications", params={"limit": 1000}).json()) == 200


def test_list_skips_ids_whose_record_has_disappeared(client, send, redis_conn):
    """If a notification hash is missing (e.g. deleted by hand), the list must not crash."""
    first, second = send().json()["id"], send().json()["id"]
    redis_conn.delete(f"notification:{first}")
    assert [n["id"] for n in client.get("/notifications").json()] == [second]


def test_failed_notifications_are_listed_too(client, send, monkeypatch):
    send()

    def smtp_down(*_):
        raise OSError("SMTP down")

    monkeypatch.setattr(main.mailer, "send_email", smtp_down)
    send()
    assert [n["status"] for n in client.get("/notifications").json()] == ["FAILED", "SENT"]
