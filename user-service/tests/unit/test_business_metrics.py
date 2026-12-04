"""Business metrics and log lines of the User Service."""
import json


def app_lines(json_logs):
    return [line for line in json_logs if line["logger"] != "httpx"]  # httpx = the TestClient itself


def test_registration_is_counted_and_logged(register, metric, json_logs):
    before = metric("parcelflow_users_registered_total")
    uid = register().json()["id"]
    assert metric("parcelflow_users_registered_total") == before + 1
    line = next(line for line in json_logs if line["message"] == "user registered")
    assert line["user_id"] == uid and line["request_id"] != "-"


def test_a_refused_registration_is_not_counted(register, metric):
    register()
    before = metric("parcelflow_users_registered_total")
    assert register().status_code == 409
    assert metric("parcelflow_users_registered_total") == before


def test_logins_are_counted_by_result(register, login, metric):
    register()
    ok, ko = metric("parcelflow_logins_total", result="success"), metric("parcelflow_logins_total", result="failure")
    login()
    login(password="wrong-password")
    login(email="nobody@example.com")
    assert metric("parcelflow_logins_total", result="success") == ok + 1
    assert metric("parcelflow_logins_total", result="failure") == ko + 2


def test_a_failed_login_is_a_warning_without_the_email(register, login, json_logs):
    register()
    login(password="wrong-password")
    line = next(line for line in json_logs if line["message"] == "login failed")
    assert line["level"] == "WARNING"
    assert "alice@example.com" not in json.dumps(app_lines(json_logs))


def test_both_login_series_exist_before_any_login(client):
    text = client.get("/metrics").text
    assert 'parcelflow_logins_total{result="success"}' in text
    assert 'parcelflow_logins_total{result="failure"}' in text
