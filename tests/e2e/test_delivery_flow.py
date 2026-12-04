"""The main business flow, across all 4 services (the old smoke_test.sh, now with assertions)."""
import requests

TIMEOUT = 10


def test_all_services_are_healthy(urls):
    for base, name in [(urls.user, "user-service"), (urls.dispatch, "dispatching-service"),
                       (urls.parcel, "parcel-service"), (urls.notification, "notification-service")]:
        assert requests.get(f"{base}/health", timeout=TIMEOUT).json()["service"] == name


def test_customer_registers_and_logs_in(urls, email):
    r = requests.post(f"{urls.user}/users", timeout=TIMEOUT,
                      json={"email": email, "full_name": "E2E Customer", "password": "password123"})
    assert r.status_code == 201, r.text
    token = requests.post(f"{urls.user}/auth/login", timeout=TIMEOUT,
                          json={"email": email, "password": "password123"}).json()["access_token"]
    me = requests.get(f"{urls.user}/auth/me", timeout=TIMEOUT, headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200 and me.json()["email"] == email


def test_full_delivery_flow(urls, email, new_parcel, dispatch, move, eventually):
    # 1. Register a parcel (Parcel Service -> Notification Service -> Mailpit)
    parcel = new_parcel()

    # 2. Assign it to a driver (Dispatching Service -> Parcel Service)
    r = dispatch(parcel["id"])
    assert r.status_code == 201, r.text
    dispatch_id = r.json()["id"]
    assert requests.get(f"{urls.parcel}/parcels/{parcel['id']}", timeout=TIMEOUT).json()["status"] == "DISPATCHED"

    # 3. Move the delivery forward
    for step in ["IN_TRANSIT", "OUT_FOR_DELIVERY", "DELIVERED"]:
        r = move(dispatch_id, step)
        assert r.status_code == 200, r.text

    # 4. The customer tracks the parcel: the full history is there
    tracked = requests.get(f"{urls.parcel}/parcels/track/{parcel['tracking_number']}", timeout=TIMEOUT).json()
    assert [h["status"] for h in tracked["history"]] == [
        "CREATED", "DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY", "DELIVERED"]

    # 5. One notification per status change, all sent
    notes = requests.get(f"{urls.notification}/notifications", params={"recipient": email}, timeout=TIMEOUT).json()
    assert len(notes) == 5 and all(n["status"] == "SENT" for n in notes)

    # 6. And the 5 emails really reached the inbox
    def five_emails_in_inbox():
        r = requests.get(f"{urls.mailpit}/api/v1/search", params={"query": f"to:{email}"}, timeout=TIMEOUT)
        return len(r.json()["messages"]) == 5

    eventually(five_emails_in_inbox, message="the 5 emails did not reach Mailpit")
