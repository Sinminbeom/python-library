from typing import TYPE_CHECKING, TypeVar

from pydantic import BaseModel, ConfigDict, SerializeAsAny, field_validator

from python_library.messaging.protocol.envelope import Envelope


class Message[P: BaseModel](BaseModel):
    model_config = ConfigDict(frozen=True)

    envelope: Envelope
    # Message[BaseModel]처럼 선언 타입이 상위 모델이면 pydantic은 선언 타입의 필드만 직렬화해 payload가 {}가 된다.
    payload: SerializeAsAny[P]

    # payload 타입이 정해지지 않은 Message(타입 인자 없음, Message[Any], Message[BaseModel])는 dict를 그대로 두거나
    # 필드 없는 BaseModel로 바꿔 받아들이고, Message[모델 | None]은 None을 받아들인다. 어느 쪽이든 보낼 때 실패하므로 막는다.
    # Message[모델]과 그 하위 클래스는 dict를 그 모델로 검증하므로 통과한다.
    @field_validator("payload")
    @classmethod
    def _require_model_instance(cls, value: object) -> object:
        if not isinstance(value, BaseModel) or type(value) is BaseModel:
            raise ValueError("payload must be a pydantic model instance")
        return value

    # payload 모델은 보통 frozen이 아니라서 pydantic 기본 hash가 실패한다. 같은 메시지는 봉투가 같으므로 봉투 ID로 hash한다.
    def __hash__(self) -> int:
        return hash(self.envelope.id)


# 3.1.0에서 모듈 수준으로 공개한 P를 import하던 코드가 깨지지 않도록 남긴다. 이 패키지 안에서는 쓰지 않는다.
# 실행 중에는 Message 자신의 타입 매개변수를 내보내야 Message[P]가 3.1.0처럼 Message 자체가 된다.
# 타입 검사기는 그 값을 타입 변수로 보지 못하므로, 타입 검사 때는 같은 조건의 TypeVar로 보이게 한다.
if TYPE_CHECKING:
    P = TypeVar("P", bound=BaseModel)
else:
    P = Message.__type_params__[0]
    # PEP 695 타입 매개변수는 모듈이 typing으로 잡혀 pickle이 typing.P를 찾다 실패하므로, 3.1.0처럼 이 모듈에서 찾게 한다.
    P.__module__ = __name__
