from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Self

from pydantic import BaseModel

from python_library.messaging.protocol.envelope import Envelope
from python_library.messaging.protocol.message import Message
from python_library.messaging.protocol.stream_codec import StreamCodec


# MappingProxyType은 pickle과 deepcopy가 되지 않아 Delivery를 다른 프로세스로 넘길 수 없으므로 직접 감싼다.
class _ReadOnlyFields(Mapping[str, str]):
    def __init__(self, fields: Mapping[str, str]) -> None:
        self._fields = dict(fields)

    def __getitem__(self, key: str) -> str:
        return self._fields[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._fields)

    def __len__(self) -> int:
        return len(self._fields)

    def __repr__(self) -> str:
        return repr(self._fields)


@dataclass(frozen=True)
class Delivery:
    """전송이 넘겨준 메시지 한 건과 ack에 필요한 정보.

    ``envelope.attempt``는 보낸 쪽이 적은 값(``send()``는 1로 적는다)에 이 그룹으로 다시 전달된 횟수를 더한 값이다.
    ``fields``는 전송에서 읽은 필드 그대로(읽기 전용)라서 이 버전이 모르는 필드도 남아 있다.
    pickle할 수 있으므로 다른 프로세스로 넘겨 처리해도 된다. 다만 ack 등 처리 결과는 이 전달을 받은 전송 객체로 알린다.
    전송은 메시지 유형별 페이로드 타입을 모르므로, 받는 쪽이 봉투의 ``type``과 ``version``으로 타입을 찾아 ``decode()``한다.
    """

    address: str
    group: str | None
    receipt: str
    envelope: Envelope
    fields: Mapping[str, str] = field(hash=False)

    @classmethod
    def from_fields(
        cls,
        address: str,
        group: str | None,
        receipt: str,
        fields: Mapping[str, str],
        delivery_count: int,
    ) -> Self:
        """전송에서 읽은 필드로 만든다. ``delivery_count``는 이 그룹에 전달된 횟수이고 처음 전달이 1이다.

        봉투를 읽을 수 없거나 페이로드가 없거나 JSON이 아니면 ``ValueError``를 던진다.
        """
        envelope = StreamCodec.decode_envelope(fields)
        payload = StreamCodec.decode_payload(fields)
        # 스키마는 받는 쪽이 decode()할 때 확인하지만, JSON으로 읽을 수 없는 페이로드는 어떤 핸들러도 읽지 못하고
        # 다시 전달만 반복하므로 여기서 걸러 DLQ로 보낸다.
        StreamCodec.require_json(payload)
        return cls(
            address=address,
            group=group,
            receipt=receipt,
            envelope=envelope.model_copy(
                update={"attempt": envelope.attempt + delivery_count - 1}
            ),
            fields=_ReadOnlyFields(fields),
        )

    def decode[P: BaseModel](self, payload_type: type[P]) -> Message[P]:
        return Message(
            envelope=self.envelope,
            payload=StreamCodec.parse_payload(
                StreamCodec.decode_payload(self.fields), payload_type
            ),
        )
