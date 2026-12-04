import os

import pytest

from dbutil import reset


@pytest.fixture(scope="session")
def database_url():
    """URL of a disposable PostgreSQL+pgvector database. Its tables are wiped by tests."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        if os.environ.get("REQUIRE_DATABASE_TESTS"):
            pytest.fail("TEST_DATABASE_URL is required in CI")
        pytest.skip("TEST_DATABASE_URL not set")
    return url


@pytest.fixture(scope="session")
def pool(database_url):
    from lexcommon.db import create_pool
    from lexcommon.migrate import migrate

    migrate(database_url)
    pool = create_pool(database_url)
    yield pool
    pool.close()


@pytest.fixture
def clean_db(pool):
    reset(pool)
    return pool

