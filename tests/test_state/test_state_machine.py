from enum import Enum
from typing import ClassVar

import pytest

from python_library.state import StateMachine, Transition, abState


class E(Enum):
    A = "A"
    B = "B"
    C = "C"
    UNKNOWN = "UNKNOWN"


class Owner:
    def __init__(self) -> None:
        self.log: list[tuple[object, ...]] = []
        # 다음 훅 호출에서 반환할 전환. (상태 id, 훅 이름)으로 지정한다
        self.next: dict[tuple[E, str], Transition[E]] = {}
        self.fsm = StateMachine(
            owner=self,
            states={E.A: StateA, E.B: StateB, E.C: StateC},
            initial=E.A,
        )


class _Recording(abState[Owner, E]):
    id: E

    def on_enter(self, owner: Owner, dto: object) -> Transition[E] | None:
        owner.log.append((self.id, "enter", dto))
        return owner.next.pop((self.id, "enter"), None)

    def on_leave(self, owner: Owner) -> None:
        owner.log.append((self.id, "leave"))

    def on_proc_every_frame(self, owner: Owner) -> Transition[E] | None:
        owner.log.append((self.id, "frame"))
        return owner.next.pop((self.id, "frame"), None)


class StateA(_Recording):
    id = E.A


class StateB(_Recording):
    id = E.B


class StateC(_Recording):
    id = E.C


# README가 권장하는 형태: owner → 상태 → StateMachine 하위 클래스 순으로 정의한다
class Game:
    def __init__(self) -> None:
        self.seen_fsm: object = None
        self.fsm = GameStateMachine(self)


class SelfReferencingState(abState[Game, E]):
    def on_enter(self, owner: Game, dto: object) -> Transition[E] | None:
        owner.seen_fsm = owner.fsm
        return None

    def on_proc_every_frame(self, owner: Game) -> Transition[E] | None:
        return None


class GameStateMachine(StateMachine[Game, E]):
    STATES: ClassVar = {E.A: SelfReferencingState}
    INITIAL: ClassVar = E.A

    def __init__(self, owner: Game) -> None:
        super().__init__(owner, self.STATES, self.INITIAL)


def test_initial_state_enters_on_first_tick_not_in_constructor():
    owner = Owner()

    assert owner.fsm.current_id is None
    assert owner.log == []

    owner.fsm.tick()

    assert owner.fsm.current_id is E.A
    assert owner.log == [(E.A, "enter", None), (E.A, "frame")]


def test_subclassed_machine_enters_after_owner_constructor_finishes():
    game = Game()
    game.fsm.tick()

    assert game.seen_fsm is game.fsm
    assert game.fsm.current_id is E.A


def test_constructor_does_not_call_overridden_request():
    class RecordingMachine(StateMachine[Owner, E]):
        def __init__(self, owner: Owner) -> None:
            super().__init__(owner, {E.A: StateA, E.B: StateB}, E.A)
            self.history: list[E] = []  # 부모 생성자가 끝난 뒤에 만든다

        def request(self, state_id: E, dto: object = None) -> None:
            self.history.append(state_id)
            super().request(state_id, dto)

    owner = Owner()
    owner.fsm = RecordingMachine(owner)

    assert owner.fsm.history == []

    owner.fsm.tick()
    owner.fsm.request(E.B)
    owner.fsm.tick()

    assert owner.fsm.history == [E.B]
    assert owner.fsm.current_id is E.B


def test_request_applies_on_next_tick_with_leave_enter_frame_order():
    owner = Owner()
    owner.fsm.tick()
    owner.log.clear()

    owner.fsm.request(E.B, dto={"score": 1})

    assert owner.fsm.current_id is E.A
    assert owner.log == []

    owner.fsm.tick()

    assert owner.fsm.current_id is E.B
    assert owner.log == [(E.A, "leave"), (E.B, "enter", {"score": 1}), (E.B, "frame")]


def test_transition_returned_from_on_enter_is_applied_on_next_tick():
    owner = Owner()
    owner.next[(E.B, "enter")] = Transition(E.C)
    owner.fsm.tick()
    owner.fsm.request(E.B)

    owner.fsm.tick()
    assert owner.fsm.current_id is E.B

    owner.fsm.tick()
    assert owner.fsm.current_id is E.C


def test_request_made_inside_on_enter_is_kept():
    class RequestingState(abState[Owner, E]):
        def on_enter(self, owner: Owner, dto: object) -> Transition[E] | None:
            owner.fsm.request(E.C)
            return None

        def on_proc_every_frame(self, owner: Owner) -> Transition[E] | None:
            return None

    owner = Owner()
    owner.fsm = StateMachine(
        owner=owner, states={E.B: RequestingState, E.C: StateC}, initial=E.B
    )

    owner.fsm.tick()
    owner.fsm.tick()

    assert owner.fsm.current_id is E.C


def test_request_inside_on_leave_raises_and_request_works_again_after():
    class LeaveRequestingState(abState[Owner, E]):
        def on_leave(self, owner: Owner) -> None:
            owner.fsm.request(E.C)

        def on_proc_every_frame(self, owner: Owner) -> Transition[E] | None:
            return None

    owner = Owner()
    owner.fsm = StateMachine(
        owner=owner, states={E.A: LeaveRequestingState, E.C: StateC}, initial=E.A
    )
    owner.fsm.tick()
    owner.fsm.request(E.C)

    with pytest.raises(RuntimeError):
        owner.fsm.tick()

    assert owner.fsm.current_id is E.A

    # on_leave가 예외로 끝나도 막힘이 풀려 바깥에서는 다시 요청할 수 있다
    owner.fsm.request(E.C)


def test_transition_returned_from_frame_is_applied_on_next_tick():
    owner = Owner()
    owner.next[(E.A, "frame")] = Transition(E.B, dto="from-frame")

    owner.fsm.tick()
    assert owner.fsm.current_id is E.A

    owner.fsm.tick()
    assert owner.fsm.current_id is E.B
    assert (E.B, "enter", "from-frame") in owner.log


def test_later_request_overrides_pending_transition():
    owner = Owner()
    owner.next[(E.A, "frame")] = Transition(E.B)
    owner.fsm.tick()

    owner.fsm.request(E.C)
    owner.fsm.tick()

    assert owner.fsm.current_id is E.C
    assert not any(entry[0] is E.B for entry in owner.log)


def test_hooks_run_once_per_tick_after_entering():
    owner = Owner()

    owner.fsm.tick()
    owner.fsm.tick()
    owner.fsm.tick()

    assert owner.log == [
        (E.A, "enter", None),
        (E.A, "frame"),
        (E.A, "frame"),
        (E.A, "frame"),
    ]


def test_request_to_current_state_re_enters():
    owner = Owner()
    owner.fsm.tick()
    owner.log.clear()

    owner.fsm.request(E.A)
    owner.fsm.tick()

    assert owner.log == [(E.A, "leave"), (E.A, "enter", None), (E.A, "frame")]


def test_request_with_unregistered_id_raises_and_keeps_current_state():
    owner = Owner()
    owner.fsm.tick()
    owner.log.clear()

    with pytest.raises(ValueError):
        owner.fsm.request(E.UNKNOWN)

    owner.fsm.tick()
    assert owner.fsm.current_id is E.A
    assert owner.log == [(E.A, "frame")]


def test_returned_transition_with_unregistered_id_raises_and_keeps_current_state():
    owner = Owner()
    owner.fsm.tick()
    owner.next[(E.A, "frame")] = Transition(E.UNKNOWN)

    with pytest.raises(ValueError):
        owner.fsm.tick()

    owner.log.clear()
    owner.fsm.tick()
    assert owner.fsm.current_id is E.A
    assert owner.log == [(E.A, "frame")]


def test_unregistered_initial_raises():
    owner = Owner()

    with pytest.raises(ValueError):
        StateMachine(owner=owner, states={E.A: StateA}, initial=E.B)


def test_machines_built_from_same_state_class_do_not_share_state_data_or_owner():
    class Counter:
        def __init__(self) -> None:
            self.frames: list[int] = []
            self.fsm = StateMachine(
                owner=self, states={E.A: CountingState}, initial=E.A
            )

    class CountingState(abState[Counter, E]):
        def on_enter(self, owner: Counter, dto: object) -> Transition[E] | None:
            self.count = 0
            return None

        def on_proc_every_frame(self, owner: Counter) -> Transition[E] | None:
            self.count += 1
            owner.frames.append(self.count)
            return None

    first = Counter()
    second = Counter()

    first.fsm.tick()
    first.fsm.tick()
    second.fsm.tick()

    assert first.frames == [1, 2]
    assert second.frames == [1]
