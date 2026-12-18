from python_library.messaging.transport.redis_stream.redis_stream_client import (
    RedisStreamClient,
)
from python_library.messaging.transport.stream_client import IStreamClient
from python_library.messaging.transport.transport_info_factory import (
    ITransportInfoFactory,
)


class RedisStreamTransportInfoFactory(ITransportInfoFactory):
    """모든 전송이 ``client`` 하나를 함께 쓴다. redis-py 클라이언트가 커넥션 풀을 두므로 스레드끼리 함께 써도 된다.

    ``client``를 닫는 일은 만든 쪽이 맡는다.
    """

    def __init__(self, client: RedisStreamClient) -> None:
        self._client = client

    def create_stream_client(self) -> IStreamClient:
        return self._client
