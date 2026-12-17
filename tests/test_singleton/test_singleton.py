import threading
import time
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


def test_concurrent_first_instance_creates_one():
    class Slow(Singleton):
        calls = 0

        def __init__(self) -> None:
            # 생성 구간을 넓혀 잠금이 없으면 여러 스레드가 함께 들어오게 한다
            time.sleep(0.05)
            Slow.calls += 1

    barrier = threading.Barrier(8)
    results: list[Slow] = []

    def call() -> None:
        barrier.wait()
        results.append(Slow.instance())

    threads = [threading.Thread(target=call) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert Slow.calls == 1
    assert all(r is results[0] for r in results)


def test_subclass_does_not_receive_parent_instance():
    class Parent(Singleton):
        pass

    class Child(Parent):
        pass

    parent = Parent.instance()
    child = Child.instance()

    assert child is not parent
    assert type(child) is Child


def test_reset_affects_only_own_class():
    class Parent(Singleton):
        pass

    class Child(Parent):
        pass

    parent = Parent.instance()
    child = Child.instance()

    Parent.reset()

    assert Child.instance() is child
    assert Parent.instance() is not parent


def test_first_creation_of_other_class_does_not_wait():
    entered = threading.Event()
    release = threading.Event()

    class Blocking(Singleton):
        def __init__(self) -> None:
            entered.set()
            release.wait(timeout=5)

    class Other(Singleton):
        pass

    blocker = threading.Thread(target=Blocking.instance)
    blocker.start()
    try:
        # Blocking이 자기 잠금을 쥔 채 생성자 안에 있는 동안 Other를 만든다
        assert entered.wait(timeout=1)
        other = threading.Thread(target=Other.instance)
        other.start()
        other.join(timeout=1)

        assert not other.is_alive()
    finally:
        release.set()
        blocker.join()


def test_reentrant_instance_in_constructor_raises_instead_of_hanging():
    class Reentrant(Singleton):
        def __init__(self) -> None:
            Reentrant.instance()

    errors: list[BaseException] = []

    def call() -> None:
        try:
            Reentrant.instance()
        except RecursionError as e:
            errors.append(e)

    # 잠금이 재진입을 막으면 멈추므로 별도 스레드에서 부르고 시간 제한을 둔다
    worker = threading.Thread(target=call, daemon=True)
    worker.start()
    worker.join(timeout=5)

    assert not worker.is_alive()
    assert len(errors) == 1


def test_subclass_attributes_with_same_names_are_kept():
    class Cache(Singleton):
        _LOCK = "cache lock"
        _instance = "cache value"

    Cache.instance()

    assert Cache._LOCK == "cache lock"
    assert Cache._instance == "cache value"
