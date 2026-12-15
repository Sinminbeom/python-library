import os
from dataclasses import dataclass

import pytest


@dataclass(frozen=True)
class PostgresqlConnInfo:
    url: str
    user_name: str
    password: str


@pytest.fixture
def pg_conn_info() -> PostgresqlConnInfo:
    names = [
        "PYTHON_LIBRARY_TEST_PG_URL",
        "PYTHON_LIBRARY_TEST_PG_USER",
        "PYTHON_LIBRARY_TEST_PG_PASSWORD",
    ]
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        pytest.skip(f"{', '.join(missing)} is not set")

    url, user_name, password = (os.environ[name] for name in names)
    return PostgresqlConnInfo(url, user_name, password)
