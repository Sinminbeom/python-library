from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class Transition[IdT: Enum]:
    """다음에 들어갈 상태와 그 상태의 ``on_enter``에 넘길 데이터."""

    id: IdT
    dto: object = None
