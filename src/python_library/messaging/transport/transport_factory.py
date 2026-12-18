from datetime import timedelta

from python_library.messaging.transport.stream_transport import StreamTransport
from python_library.messaging.transport.transport import ITransport
from python_library.messaging.transport.transport_info_factory import (
    ITransportInfoFactory,
)


class TransportFactory:
    """부품 팩토리로 전송 객체를 조립한다. 런타임은 이것과 ``ITransport``만 받는다.

    백엔드는 넘겨준 ``ITransportInfoFactory``가 정하므로, 백엔드를 바꿀 때는 부품 팩토리만 바꾼다.
    같은 그룹의 소비자는 같은 ``claim_idle``과 ``max_deliveries``를 써야 하므로, 한 서비스의 전송은 팩토리 하나로 만든다.
    ``None``이면 ``StreamTransport``의 기본값(30초, 5회)을 쓴다.
    """

    def __init__(
        self,
        info_factory: ITransportInfoFactory,
        claim_idle: timedelta | None = None,
        max_deliveries: int | None = None,
    ) -> None:
        self._info_factory = info_factory
        self._claim_idle = claim_idle
        self._max_deliveries = max_deliveries

    def create_transport(self, consumer: str) -> ITransport:
        """``consumer``는 동시에 살아 있는 전송 객체마다 달라야 한다(``ITransport`` 참고)."""
        return StreamTransport(
            self._info_factory.create_stream_client(),
            consumer,
            self._claim_idle,
            self._max_deliveries,
        )
