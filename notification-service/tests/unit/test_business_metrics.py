"""Business metrics and log lines of the Notification Service."""
import json

from app import main


def test_a_sent_email_is_counted_and_logged(send, metric, json_logs):
    before = metric("parcelflow_notifications_total", status="SENT")
    notification_id = send().json()["id"]
    assert metric("parcelflow_notifications_total", status="SENT") == before + 1
    line = next(line for line in json_logs if line["message"] == "notification sent")
    assert line["notification_id"] == notification_id and line["level"] == "INFO"


def test_a_failed_email_is_counted_and_logged(send, monkeypatch, metric, json_logs):
    def smtp_down(*_):
        raise RuntimeError("SMTP down")

    monkeypatch.setattr(main.mailer, "send_email", smtp_down)
    before = metric("parcelflow_notifications_total", status="FAILED")
    assert send().json()["status"] == "FAILED"
    assert metric("parcelflow_notifications_total", status="FAILED") == before + 1
    line = next(line for line in json_logs if line["message"] == "notification failed")
    assert line["level"] == "WARNING" and line["error"] == "SMTP down"


def test_redis_down_is_logged_and_not_counted(send, redis_server, metric, json_logs):
    redis_server.connected = False
    sent, failed = metric("parcelflow_notifications_total", status="SENT"), metric("parcelflow_notifications_total", status="FAILED")
    assert send().status_code == 503
    assert metric("parcelflow_notifications_total", status="SENT") == sent
    assert metric("parcelflow_notifications_total", status="FAILED") == failed
    line = next(line for line in json_logs if line["message"] == "notification not stored")
    assert line["level"] == "ERROR"


def test_the_recipient_is_not_in_the_logs(send, json_logs):
    send()
    assert "bob@example.com" not in json.dumps([line for line in json_logs if line["logger"] != "httpx"]).lower()


def test_both_series_exist_before_any_email(client):
    text = client.get("/metrics").text
    assert 'parcelflow_notifications_total{status="SENT"}' in text
    assert 'parcelflow_notifications_total{status="FAILED"}' in text
