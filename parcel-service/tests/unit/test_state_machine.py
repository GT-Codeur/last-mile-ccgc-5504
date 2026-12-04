"""The parcel status rules (TRANSITIONS in app/main.py): every one of the 7 x 7 = 49 pairs is tested."""
import pytest

from app import main
from app.schemas import ParcelStatus

STATUSES = [s.value for s in ParcelStatus]
FINAL = ["DELIVERED", "CANCELLED"]


def test_every_status_has_rules_and_targets_are_valid():
    assert set(main.TRANSITIONS) == set(STATUSES)
    assert all(targets <= set(STATUSES) for targets in main.TRANSITIONS.values())


def test_final_statuses_allow_nothing():
    assert all(main.TRANSITIONS[s] == set() for s in FINAL)


def test_every_status_except_created_can_be_reached():
    reachable = set().union(*main.TRANSITIONS.values())
    assert reachable == set(STATUSES) - {"CREATED"}


def test_nothing_can_go_back_to_created():
    assert all("CREATED" not in targets for targets in main.TRANSITIONS.values())


@pytest.mark.parametrize("current", STATUSES)
@pytest.mark.parametrize("target", STATUSES)
def test_transition(client, stored_parcel, notifications, current, target):
    pid = stored_parcel(current)
    r = client.patch(f"/parcels/{pid}/status", json={"status": target, "note": "test"})
    if target in main.TRANSITIONS[current]:
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == target
        assert [h["status"] for h in body["history"]] == [current, target]
        assert body["history"][-1]["note"] == "test"
        assert notifications == [(target, "test")]
    else:
        assert r.status_code == 409
        assert r.json()["detail"] == f"Cannot change status from {current} to {target}"
        assert notifications == []  # a refused change never notifies the customer
        assert client.get(f"/parcels/{pid}").json()["status"] == current  # unchanged
