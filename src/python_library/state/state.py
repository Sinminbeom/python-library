from abc import ABC, abstractmethod
from enum import Enum

from python_library.state.transition import Transition


class abState[OwnerT, IdT: Enum](ABC):
    """상태 하나의 동작. ``StateMachine``이 owner를 인자로 넘겨 훅을 부른다.

    다음 상태로 가려면 훅에서 ``Transition``을 반환한다. 반환한 전환은 다음 ``tick()``에 적용된다.
    상태 객체는 machine마다 factory로 새로 만들어지므로, 진입할 때마다 쓰는 데이터(점수·타이머 등)를 필드에 둬도 된다.
    """

    def on_enter(self, owner: OwnerT, dto: object) -> Transition[IdT] | None:
        """이 상태로 들어올 때 한 번 불린다. 같은 tick에 이어서 ``on_proc_every_frame``이 불린다."""
        return None

    def on_leave(self, owner: OwnerT) -> None:
        """이 상태에서 나갈 때 한 번 불린다. 목적지는 이미 정해져 있으므로 여기서는 전환을 요청할 수 없다."""
        return None

    @abstractmethod
    def on_proc_every_frame(self, owner: OwnerT) -> Transition[IdT] | None:
        """이 상태인 동안 ``tick()``마다 불린다."""
