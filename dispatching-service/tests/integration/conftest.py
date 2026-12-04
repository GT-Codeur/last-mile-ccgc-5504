import pytest
from sqlalchemy import create_engine
from testcontainers.postgres import PostgresContainer


@pytest.fixture(scope="session")
def postgres_url():
    # Same image as docker-compose.yml and k8s/11-dispatch-db.yaml. Started ONCE per test run.
    with PostgresContainer("postgres:16-alpine") as pg:
        yield pg.get_connection_url()


@pytest.fixture
def engine(postgres_url):
    eng = create_engine(postgres_url, pool_pre_ping=True)
    yield eng
    eng.dispose()
