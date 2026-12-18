from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class StreamEntry:
    """``IStreamClient``가 가져온 항목 한 건.

    ``delivery_count``는 이 그룹에 전달된 횟수이고 처음 전달이 1이다.
    ``fields``가 ``None``이면 처리 중에 저장소에서 지워진 항목이라 클라이언트가 이미 처리를 끝냈다. 전송은 건너뛴다.
    """

    entry_id: str
    fields: Mapping[str, str] | None
    delivery_count: int
