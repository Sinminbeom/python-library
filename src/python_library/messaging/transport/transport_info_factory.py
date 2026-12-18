from abc import ABC, abstractmethod

from python_library.messaging.transport.stream_client import IStreamClient


class ITransportInfoFactory(ABC):
    """전송을 조립할 부품을 백엔드 하나에 맞춰 만든다.

    부품을 여러 전송이 함께 쓸지, 전송마다 새로 만들지는 구현이 정한다.
    브로커에 따라 부품이 늘면(토픽을 미리 만드는 일 등) 여기에 생성 메서드를 더한다.
    """

    @abstractmethod
    def create_stream_client(self) -> IStreamClient:
        """전송 객체 하나가 쓸 스트림 클라이언트를 돌려준다."""
