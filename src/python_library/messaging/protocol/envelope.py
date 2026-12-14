import sys
from datetime import UTC, datetime
from typing import ClassVar, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from python_library.messaging.protocol.message_kind import E_MESSAGE_KIND

if sys.version_info >= (3, 14):
    from uuid import uuid7
else:
    from uuid6 import uuid7


class Envelope(BaseModel):
    """메시지의 라우팅과 추적 정보.

    필드 구성은 CloudEvents(id, specversion, type, source, time)를 참고했지만 그 규격을 그대로 따르지는 않는다.
    """

    # 새 버전이 추가한 필드를 구버전이 읽어도 깨지지 않도록 모르는 필드는 버린다.
    model_config = ConfigDict(frozen=True, extra="ignore")

    SPEC_VERSION: ClassVar[int] = 1

    id: UUID
    # 호환이 깨지는 변경은 specversion을 올린다. 구버전은 새 형식을 잘못 읽는 대신 읽지 못한 메시지로 처리해야 하므로,
    # 처음 배포하는 버전부터 지원 범위를 검사한다.
    specversion: int = Field(default=SPEC_VERSION, ge=1, le=SPEC_VERSION)
    type: str
    version: int
    kind: E_MESSAGE_KIND
    source: str
    target: str | None = None
    correlation_id: UUID
    causation_id: UUID | None = None
    reply_to: str | None = None
    partition_key: str | None = None
    deadline: AwareDatetime | None = None
    attempt: int = Field(default=1, ge=1)
    traceparent: str | None = None
    time: AwareDatetime
    content_type: str = "application/json"

    @classmethod
    def new(
        cls,
        type: str,
        version: int,
        kind: E_MESSAGE_KIND,
        source: str,
        *,
        target: str | None = None,
        correlation_id: UUID | None = None,
        causation_id: UUID | None = None,
        reply_to: str | None = None,
        partition_key: str | None = None,
        deadline: datetime | None = None,
        traceparent: str | None = None,
    ) -> Self:
        """UUIDv7 ID와 현재 시각으로 봉투를 만든다. ``correlation_id``를 주지 않으면 새 흐름의 시작으로 보고 자기 ID를 쓴다.

        ``deadline``은 시간대가 있는 ``datetime``이어야 한다. 없으면 ``ValidationError``가 난다.
        """
        message_id = uuid7()
        return cls(
            id=message_id,
            type=type,
            version=version,
            kind=kind,
            source=source,
            target=target,
            correlation_id=correlation_id or message_id,
            causation_id=causation_id,
            reply_to=reply_to,
            partition_key=partition_key,
            deadline=deadline,
            traceparent=traceparent,
            time=datetime.now(UTC),
        )
