import mongomock
import pytest


@pytest.fixture
def collection():
    # A brand-new in-memory MongoDB for every test
    return mongomock.MongoClient().parceldb.parcels
