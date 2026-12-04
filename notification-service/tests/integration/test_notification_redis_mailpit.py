"""Integration tests: the Notification Service with a real Redis 7 and a real SMTP server (Mailpit)."""
import requests

from app import mailer


def test_ready_against_real_redis(client):
    assert client.get("/ready").json() == {"status": "ready"}


def test_email_really_arrives_and_is_stored_in_redis(client, send, inbox, redis_conn):
    r = send()
    assert r.status_code == 201 and r.json()["status"] == "SENT"

    messages = inbox("bob@example.com")
    assert len(messages) == 1
    assert messages[0]["Subject"] == "Parcel PCL-1234ABCD: delivered"
    assert messages[0]["From"]["Address"] == mailer.SMTP_FROM

    stored = redis_conn.hgetall(f"notification:{r.json()['id']}")
    assert stored["status"] == "SENT" and stored["recipient"] == "bob@example.com"


def test_email_body_is_delivered_unchanged(send, inbox, outbox):
    send(message="Hello Bob, your parcel PCL-1234ABCD is now: delivered.")
    message_id = inbox("bob@example.com")[0]["ID"]
    full = requests.get(f"{outbox}/message/{message_id}", timeout=5).json()
    assert full["Text"].strip() == "Hello Bob, your parcel PCL-1234ABCD is now: delivered."


def test_redis_keys_follow_the_documented_layout(send, redis_conn):
    first, second = send().json()["id"], send(recipient="amy@example.com").json()["id"]
    assert redis_conn.get("notification:seq") == "2"
    assert redis_conn.lrange("notifications:all", 0, -1) == [str(second), str(first)]
    assert redis_conn.lrange("notifications:recipient:bob@example.com", 0, -1) == [str(first)]
    assert redis_conn.lrange("notifications:recipient:amy@example.com", 0, -1) == [str(second)]


def test_history_on_real_redis(client, send, inbox):
    for i in range(3):
        send(subject=f"s{i}")
    listed = client.get("/notifications", params={"recipient": "bob@example.com"}).json()
    assert [n["subject"] for n in listed] == ["s2", "s1", "s0"]
    assert len(inbox("bob@example.com", expected=3)) == 3


def test_smtp_server_unreachable_is_recorded_as_failed(client, send, monkeypatch):
    monkeypatch.setattr(mailer, "SMTP_PORT", 1)  # nothing listens there: connection refused
    r = send()
    assert r.status_code == 201
    assert r.json()["status"] == "FAILED" and r.json()["error"]
    assert client.get(f"/notifications/{r.json()['id']}").json()["status"] == "FAILED"
