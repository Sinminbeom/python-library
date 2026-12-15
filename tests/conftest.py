import multiprocessing
from collections.abc import Iterator

import pytest


@pytest.fixture
def forkserver(request: pytest.FixtureRequest) -> Iterator[None]:
    if "forkserver" not in multiprocessing.get_all_start_methods():
        pytest.skip("forkserver is not available on this platform")
    # 자식은 테스트 모듈을 이름으로 import해 프로세스 클래스를 찾는다. importlib 모드는 테스트 폴더를 sys.path에 넣지 않는다.
    if request.config.getoption("importmode") == "importlib":
        pytest.skip("forkserver children cannot import test modules in importlib mode")

    previous = multiprocessing.get_start_method(allow_none=True)
    multiprocessing.set_start_method("forkserver", force=True)
    yield
    multiprocessing.set_start_method(previous, force=True)
