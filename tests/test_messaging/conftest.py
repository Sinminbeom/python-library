import importlib.util
import sys
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import timedelta

import pytest

# pytest는 test로 시작하는 폴더의 conftest를 수집 전에 미리 import한다. messaging extra 없이 설치해
# 의존성이 없을 때 여기서 import가 실패하면 전체 테스트가 멈추므로, 이 폴더의 테스트 모듈은 import하지 않고 skipped로 보고한다.
_REQUIRED = ["pydantic"] if sys.version_info >= (3, 14) else ["pydantic", "uuid6"]
_MISSING = [name for name in _REQUIRED if importlib.util.find_spec(name) is None]

if _MISSING:

    class _SkippedModule(pytest.Module):
        def collect(self):
            pytest.skip(
                f"missing {', '.join(_MISSING)} (uv sync --extra messaging)",
                allow_module_level=True,
            )

    def pytest_pycollect_makemodule(module_path, parent):
        return _SkippedModule.from_parent(parent, path=module_path)

else:
    from pydantic import BaseModel

    from python_library.messaging.protocol import E_MESSAGE_KIND, Envelope, Message
    from python_library.messaging.transport import (
        InMemoryBroker,
        InMemoryTransport,
        ITransport,
    )

    class Greeting(BaseModel):
        text: str

    def _make_message(
        text: str = "hello", kind: E_MESSAGE_KIND = E_MESSAGE_KIND.COMMAND
    ) -> Message[Greeting]:
        envelope = Envelope.new("test.greeting", 1, kind, "tester/host-a/0")
        return Message(envelope=envelope, payload=Greeting(text=text))

    @pytest.fixture
    def make_message() -> Callable[..., Message[Greeting]]:
        return _make_message

    class FakeClock:
        def __init__(self) -> None:
            self.now = 0.0

        def __call__(self) -> float:
            return self.now

    @dataclass(frozen=True)
    class TransportHarness:
        make: Callable[..., ITransport]
        pass_claim_idle: Callable[[], None]
        send_raw: Callable[[str, Mapping[str, str]], None]
        read_raw: Callable[[str], list[dict[str, str]]]
        close: Callable[[], None]

    def _in_memory_harness() -> TransportHarness:
        clock = FakeClock()
        broker = InMemoryBroker(clock)
        default_claim_idle = timedelta(seconds=30)
        longest_claim_idle = default_claim_idle

        def make(
            consumer: str,
            claim_idle: timedelta = default_claim_idle,
            max_deliveries: int | None = None,
        ) -> ITransport:
            nonlocal longest_claim_idle
            longest_claim_idle = max(longest_claim_idle, claim_idle)
            return InMemoryTransport(broker, consumer, claim_idle, max_deliveries)

        def pass_claim_idle() -> None:
            clock.now += longest_claim_idle.total_seconds()

        return TransportHarness(
            make=make,
            pass_claim_idle=pass_claim_idle,
            send_raw=broker.append,
            read_raw=broker.entries,
            close=lambda: None,
        )

    @pytest.fixture(params=["in_memory"])
    def harness(request: pytest.FixtureRequest) -> Iterator[TransportHarness]:
        factories = {"in_memory": _in_memory_harness}
        harness = factories[request.param]()
        yield harness
        harness.close()
