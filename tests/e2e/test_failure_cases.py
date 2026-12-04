"""What must NOT work, checked across services."""
import requests

TIMEOUT = 10


def test_dispatching_a_missing_parcel_returns_404(dispatch):
    assert dispatch("000000000000000000000000").status_code == 404


def test_a_parcel_cannot_be_dispatched_twice(new_parcel, dispatch):
    parcel = new_parcel()
    assert dispatch(parcel["id"]).status_code == 201
    assert dispatch(parcel["id"]).status_code == 409


def test_nothing_moves_after_delivery(urls, new_parcel, dispatch, move):
    parcel = new_parcel()
    did = dispatch(parcel["id"]).json()["id"]
    for step in ["IN_TRANSIT", "OUT_FOR_DELIVERY", "DELIVERED"]:
        assert move(did, step).status_code == 200
    assert move(did, "IN_TRANSIT").status_code == 409
    # both services still agree on the final status
    assert requests.get(f"{urls.dispatch}/dispatches/{did}", timeout=TIMEOUT).json()["status"] == "DELIVERED"
    assert requests.get(f"{urls.parcel}/parcels/{parcel['id']}", timeout=TIMEOUT).json()["status"] == "DELIVERED"


def test_a_failed_delivery_can_be_retried(new_parcel, dispatch, move):
    did = dispatch(new_parcel()["id"]).json()["id"]
    for step in ["IN_TRANSIT", "OUT_FOR_DELIVERY", "FAILED", "OUT_FOR_DELIVERY", "DELIVERED"]:
        assert move(did, step).status_code == 200, step


def test_a_cancelled_parcel_stays_cancelled(urls, new_parcel, dispatch, move):
    parcel = new_parcel()
    did = dispatch(parcel["id"]).json()["id"]
    assert move(did, "CANCELLED").status_code == 200
    assert move(did, "IN_TRANSIT").status_code == 409
    assert requests.get(f"{urls.parcel}/parcels/{parcel['id']}", timeout=TIMEOUT).json()["status"] == "CANCELLED"


def test_wrong_password_is_rejected(urls, email):
    requests.post(f"{urls.user}/users", timeout=TIMEOUT,
                  json={"email": email, "full_name": "E2E", "password": "password123"})
    r = requests.post(f"{urls.user}/auth/login", timeout=TIMEOUT, json={"email": email, "password": "wrong-pass"})
    assert r.status_code == 401


def test_forged_token_is_rejected(urls):
    r = requests.get(f"{urls.user}/auth/me", timeout=TIMEOUT, headers={"Authorization": "Bearer abc.def.ghi"})
    assert r.status_code == 401
