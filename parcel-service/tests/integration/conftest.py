import pytest
from testcontainers.mongodb import MongoDbContainer


@pytest.fixture(scope="session")
def mongo_client():
    # Same image as docker-compose.yml. Started ONCE per test run.
    with MongoDbContainer("mongo:7") as mongo:
        client = mongo.get_connection_client()
        yield client
        client.close()


@pytest.fixture
def collection(mongo_client):
    db = mongo_client["parceldb_test"]
    db.drop_collection("parcels")  # every test starts with an empty collection (and no index)
    return db["parcels"]
