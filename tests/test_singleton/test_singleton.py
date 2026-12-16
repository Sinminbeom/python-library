from collections.abc import Iterator

import pytest

from python_library.singleton.singleton import Singleton


class SingletonTest(Singleton):
    def __init__(self):
        pass


@pytest.fixture(autouse=True)
def reset_singletons() -> Iterator[None]:
    yield
    SingletonTest.reset()


def test_singleton():
    singleton1 = SingletonTest.instance()
    singleton2 = SingletonTest.instance()
    assert singleton1 is singleton2


def test_reset_creates_new_instance():
    before = SingletonTest.instance()

    SingletonTest.reset()

    assert SingletonTest.instance() is not before
