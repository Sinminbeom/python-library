from collections.abc import Mapping
from typing import Any, ClassVar

from pydantic import BaseModel, TypeAdapter

from python_library.messaging.protocol.envelope import Envelope
from python_library.messaging.protocol.message import Message


class StreamCodec:
    """메시지를 이름 있는 문자열 필드로 바꾼다. 봉투 필드는 하나씩, 페이로드는 JSON 문자열 하나로 담는다."""

    PAYLOAD_FIELD: ClassVar[str] = "payload"
    CONTENT_TYPE: ClassVar[str] = "application/json"
    ORIGIN_ADDRESS_FIELD: ClassVar[str] = "origin_address"
    ORIGIN_GROUP_FIELD: ClassVar[str] = "origin_group"
    ATTEMPT_FIELD: ClassVar[str] = "attempt"
    ANY_JSON: ClassVar[TypeAdapter[Any]] = TypeAdapter(Any)
    INT: ClassVar[TypeAdapter[int]] = TypeAdapter(int)

    @classmethod
    def encode[P: BaseModel](cls, message: Message[P]) -> dict[str, str]:
        """메시지를 필드로 바꾼다.

        봉투의 ``content_type``이 JSON이 아니거나, 쓴 페이로드를 같은 모델로 다시 읽을 수 없으면 ``ValueError``를 던진다.
        """
        # 받는 쪽은 JSON이 아닌 메시지를 DLQ로 보내므로, 보내는 쪽에서 미리 막아 잘못을 보낸 쪽이 알게 한다.
        if message.envelope.content_type != cls.CONTENT_TYPE:
            raise ValueError(
                f"unsupported content_type: {message.envelope.content_type}"
            )
        fields = {
            key: str(value)
            for key, value in message.envelope.model_dump(
                mode="json", exclude_none=True
            ).items()
        }
        # 디코딩(model_validate_json)은 alias가 있으면 alias로 읽으므로 쓸 때도 alias를 쓴다.
        # round_trip이 없으면 Json[T] 필드는 풀린 값으로, computed_field는 추가 키로 써져서 다시 읽지 못한다.
        payload = message.payload.model_dump_json(by_alias=True, round_trip=True)
        # serialization_alias만 쓴 모델처럼 쓴 이름을 읽을 때 받지 못하는 페이로드는 받는 쪽 모두가 디코딩에 실패한다.
        # 모델 설정과 값에 따라 달라지므로 보내는 메시지마다 다시 읽어 보고, 실패하면 보내는 쪽에서 오류를 낸다.
        # 값이 같은지는 비교하지 않는다. private 상태, 추가 필드, 사용자 정의 타입처럼 같음을 일반적으로 판단할 수 없는 경우가 많기 때문이다.
        # 그래서 NaN·inf가 null로 쓰여 None으로 바뀌는 경우(pydantic 기본 설정)도 여기서 잡지 못한다.
        cls.parse_payload(payload, type(message.payload))
        fields[cls.PAYLOAD_FIELD] = payload
        return fields

    @classmethod
    def dead_letter(
        cls,
        fields: Mapping[str, str],
        address: str,
        group: str | None,
        delivery_count: int,
    ) -> dict[str, str]:
        """DLQ에 넣을 필드. 받은 필드를 그대로 두고, 다시 보낼 곳을 알 수 있게 원래 주소와 그룹을 더한다.

        ``attempt``에는 ``Delivery``와 같이 이 그룹으로 다시 전달된 횟수를 더한다. ``attempt``가 없거나 봉투가 읽는 규칙으로 정수가 아니면 받은 그대로 둔다.
        """
        dead = {**fields, cls.ORIGIN_ADDRESS_FIELD: address}
        dead.pop(cls.ORIGIN_GROUP_FIELD, None)
        if group is not None:
            dead[cls.ORIGIN_GROUP_FIELD] = group
        # 봉투와 같은 pydantic 규칙으로 읽어야 Delivery가 보여 준 attempt와 DLQ에 적는 값이 어긋나지 않는다.
        try:
            attempt = cls.INT.validate_python(fields[cls.ATTEMPT_FIELD])
        except (KeyError, ValueError):
            return dead
        dead[cls.ATTEMPT_FIELD] = str(attempt + delivery_count - 1)
        return dead

    @classmethod
    def decode_envelope(cls, fields: Mapping[str, str]) -> Envelope:
        """봉투를 읽는다. 읽을 수 없거나 ``content_type``이 JSON이 아니면 ``ValueError``(pydantic ``ValidationError`` 포함)를 던진다."""
        envelope = Envelope.model_validate(fields)
        if envelope.content_type != cls.CONTENT_TYPE:
            raise ValueError(f"unsupported content_type: {envelope.content_type}")
        return envelope

    @classmethod
    def decode_payload(cls, fields: Mapping[str, str]) -> str:
        """페이로드 JSON 문자열을 꺼낸다. 필드가 없으면 ``ValueError``를 던진다."""
        if cls.PAYLOAD_FIELD not in fields:
            raise ValueError(f"missing field: {cls.PAYLOAD_FIELD}")
        return fields[cls.PAYLOAD_FIELD]

    @classmethod
    def require_json(cls, payload: str) -> None:
        """페이로드를 ``decode()``와 같은 파서로 읽을 수 있는지 확인한다. 읽을 수 없으면 ``ValueError``를 던진다."""
        # 표준 json 모듈은 pydantic 파서가 거부하는 깊은 중첩이나 짝 없는 서로게이트 문자도 받아들이므로 같은 파서로 확인한다.
        cls.ANY_JSON.validate_json(payload)

    @staticmethod
    def parse_payload[P: BaseModel](payload: str, payload_type: type[P]) -> P:
        # encode()는 alias로 쓰므로 alias로 읽는다. 모델이 validate_by_alias=False여도 읽히도록 by_alias를 직접 켜고,
        # alias가 없는 필드는 이름으로 읽도록 by_name도 켠다.
        return payload_type.model_validate_json(payload, by_alias=True, by_name=True)

    @classmethod
    def decode[P: BaseModel](
        cls, fields: Mapping[str, str], payload_type: type[P]
    ) -> Message[P]:
        return Message(
            envelope=cls.decode_envelope(fields),
            payload=cls.parse_payload(cls.decode_payload(fields), payload_type),
        )
