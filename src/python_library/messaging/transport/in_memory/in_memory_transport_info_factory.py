from python_library.messaging.transport.in_memory.in_memory_stream_client import (
    InMemoryStreamClient,
)
from python_library.messaging.transport.stream_client import IStreamClient
from python_library.messaging.transport.transport_info_factory import (
    ITransportInfoFactory,
)


class InMemoryTransportInfoFactory(ITransportInfoFactory):
    """모든 전송이 메모리 버스 ``client`` 하나를 함께 쓴다. 테스트에서 여러 인스턴스를 흉내 낼 때 쓴다."""

    def __init__(self, client: InMemoryStreamClient | None = None) -> None:
        self._client = InMemoryStreamClient() if client is None else client

    def create_stream_client(self) -> IStreamClient:
        return self._client
