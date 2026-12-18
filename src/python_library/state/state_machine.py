from collections.abc import Callable, Mapping
from enum import Enum

from python_library.state.state import abState
from python_library.state.transition import Transition


class StateMachine[OwnerT, IdT: Enum]:
    """owner의 현재 상태를 들고, 예약된 전환을 ``tick()``에서 적용한 뒤 현재 상태를 실행한다.

    전환은 언제 요청해도 다음 ``tick()`` 시작에 적용되고, tick 하나에 한 번만 일어난다.
    요청이 여러 번 쌓이면 마지막 요청만 남는다. 초기 상태도 첫 ``tick()``에서 들어가므로,
    owner의 생성자 안에서 machine을 만들어도 ``on_enter``는 owner가 다 만들어진 뒤에 불린다.
    """

    def __init__(
        self,
        owner: OwnerT,
        states: Mapping[IdT, Callable[[], abState[OwnerT, IdT]]],
        initial: IdT,
    ) -> None:
        """``states``는 상태 id마다 상태 객체를 만드는 factory(보통 상태 클래스)다. machine마다 새 객체를 만든다."""
        self._owner = owner
        self._states: dict[IdT, abState[OwnerT, IdT]] = {
            state_id: factory() for state_id, factory in states.items()
        }
        self._current_id: IdT | None = None
        self._pending: Transition[IdT] | None = None
        self._leaving = False
        # request()는 하위 클래스가 재정의할 수 있어, 생성 도중에 그 코드가 돌지 않게 직접 예약한다
        self._reserve(Transition(initial))

    @property
    def current_id(self) -> IdT | None:
        """현재 상태 id. 첫 ``tick()`` 전에는 ``None``이다."""
        return self._current_id

    def request(self, state_id: IdT, dto: object = None) -> None:
        """다음 ``tick()``에 ``state_id``로 전환하도록 예약한다. 등록되지 않은 id면 ``ValueError``를 던진다.

        현재 상태와 같은 id를 요청하면 나갔다가 다시 들어온다.
        ``on_leave`` 안에서 부르면 ``RuntimeError``를 던진다. 그때는 목적지가 이미 정해져 있기 때문이다.
        """
        if self._leaving:
            raise RuntimeError(f"on_leave 중에는 전환을 요청할 수 없다: {state_id!r}")
        self._reserve(Transition(state_id, dto))

    def tick(self) -> None:
        """예약된 전환을 적용하고 현재 상태의 ``on_proc_every_frame``을 부른다."""
        self._apply_pending()
        if self._current_id is not None:
            self._reserve(
                self._states[self._current_id].on_proc_every_frame(self._owner)
            )

    def _apply_pending(self) -> None:
        # 훅이 새 전환을 예약할 수 있으므로 적용 전에 비워 둔다
        transition, self._pending = self._pending, None
        if transition is None:
            return

        next_state = self._states[transition.id]
        if self._current_id is not None:
            self._leaving = True
            try:
                self._states[self._current_id].on_leave(self._owner)
            finally:
                self._leaving = False
        self._current_id = transition.id
        self._reserve(next_state.on_enter(self._owner, transition.dto))

    def _reserve(self, transition: Transition[IdT] | None) -> None:
        if transition is None:
            return
        if transition.id not in self._states:
            raise ValueError(f"등록되지 않은 상태 id: {transition.id!r}")
        self._pending = transition
