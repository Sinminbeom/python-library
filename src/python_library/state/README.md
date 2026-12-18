# state

프레임 루프용 상태 머신(GoF State 패턴). 어떤 클래스든 `StateMachine`을 하나 들게 하면 상태에 따라 동작을 바꿀 수 있다.

## 클래스 구조

```
StateMachine[OwnerT, IdT]   # Context: 현재 상태, 예약된 전환, tick()
abState[OwnerT, IdT] (ABC)  # State: on_enter / on_leave / on_proc_every_frame 훅
Transition[IdT]             # 다음 상태 id + on_enter에 넘길 dto (frozen dataclass)
```

참조 방향은 한쪽뿐이다.

```
owner ──▶ StateMachine ──▶ abState (상태 id마다 하나)
                │              │
                └─ _pending ──▶ Transition ◀── 훅이 반환
```

상태는 owner나 machine을 필드로 들지 않는다. machine이 훅을 부를 때 owner를 인자로 넘기고, 상태는 다음 상태를 `Transition`으로 반환한다.

---

## 핵심 규칙

### 전환은 tick 경계에서만

`request(id, dto)`를 부르거나 훅에서 `Transition`을 반환하면 **예약만** 된다. 다음 `tick()`이 시작될 때 적용된다.

- 한 tick에 전환은 최대 한 번이다.
- 예약이 여러 번 쌓이면 **마지막 예약**만 남는다.
- 현재 상태와 같은 id를 예약하면 나갔다가 다시 들어온다.
- 등록되지 않은 id를 예약하면 그 자리에서 `ValueError`가 난다. 현재 상태는 바뀌지 않는다.
- `on_leave`는 전환을 요청할 수 없다. 반환 타입이 `None`이고, 안에서 `request()`를 부르면 `RuntimeError`가 난다. `on_leave`는 전환을 적용하는 도중에 불려 목적지가 이미 정해져 있으므로 정리만 한다.

### tick() 한 번의 순서

1. 예약을 꺼내고 비운다
2. 예약이 있으면: 현재 상태 `on_leave(owner)` → 다음 상태 `on_enter(owner, dto)`
3. 현재 상태 `on_proc_every_frame(owner)`

`on_enter`나 `on_proc_every_frame`이 반환한 `Transition`은 다음 tick에 적용된다.

### 초기 상태도 첫 tick에서 진입

`StateMachine(..., initial=id)`는 초기 상태를 예약만 한다. 그래서 owner의 생성자 안에서 machine을 만들어도, `on_enter`는 owner가 다 만들어진 뒤 첫 `tick()`에서 불린다. 첫 `tick()` 전의 `current_id`는 `None`이다.

### 상태 객체는 machine마다 새로

`states`에는 상태 객체가 아니라 **factory**(보통 상태 클래스)를 넘긴다. machine이 직접 만들기 때문에, 진입할 때마다 쓰는 데이터(점수·타이머 등)를 상태 필드에 둬도 다른 machine과 섞이지 않는다. 생성자 인자가 필요하면 `functools.partial`이나 `lambda`를 넘긴다.

### dto는 받는 상태가 확인한다

`dto`의 타입은 `object`다. 어떤 dto가 필요한지는 목적지 상태마다 다른데, `Transition`은 목적지를 Enum id로만 가리켜서 id별 dto 타입을 정적으로 묶을 수 없기 때문이다.

- dto는 상태마다 frozen dataclass로 정의한다(예: `PlayingEnter`). dict는 키 오타를 잡지 못한다.
- 받는 상태는 `on_enter`에서 `isinstance`로 확인한 뒤 쓴다. pyright는 확인하기 전에는 속성 접근을 막고, 확인한 뒤에는 그 타입으로 좁혀 검사한다.
- 잘못된 dto는 `TypeError`로 진입 지점에서 바로 실패시킨다. `assert`는 `python -O`에서 사라지므로 쓰지 않는다.
- dto가 필요 없는 상태는 `on_enter`를 구현하지 않거나 dto를 무시한다.

---

## 사용법

```python
from dataclasses import dataclass
from enum import Enum
from typing import ClassVar

from python_library.state import StateMachine, Transition, abState


class E_GAME_STATE(Enum):
    IDLE = "IDLE"
    PLAYING = "PLAYING"
    GAME_OVER = "GAME_OVER"


@dataclass(frozen=True)
class PlayingEnter:
    score: int


@dataclass(frozen=True)
class GameOverEnter:
    score: int


class Game:
    def __init__(self) -> None:
        self.start_pressed = False
        self.fsm = GameStateMachine(self)

    def is_game_over(self) -> bool:
        return False

    def tick(self) -> None:
        self.fsm.tick()


class IdleState(abState[Game, E_GAME_STATE]):
    def on_proc_every_frame(self, owner: Game) -> Transition[E_GAME_STATE] | None:
        if owner.start_pressed:
            return Transition(E_GAME_STATE.PLAYING, PlayingEnter(score=0))
        return None


class PlayingState(abState[Game, E_GAME_STATE]):
    def on_enter(self, owner: Game, dto: object) -> Transition[E_GAME_STATE] | None:
        if not isinstance(dto, PlayingEnter):
            raise TypeError(f"PlayingState는 PlayingEnter를 받는다: {dto!r}")
        self.score = dto.score
        return None

    def on_proc_every_frame(self, owner: Game) -> Transition[E_GAME_STATE] | None:
        self.score += 1
        if owner.is_game_over():
            return Transition(E_GAME_STATE.GAME_OVER, GameOverEnter(score=self.score))
        return None


class GameOverState(abState[Game, E_GAME_STATE]):
    def on_enter(self, owner: Game, dto: object) -> Transition[E_GAME_STATE] | None:
        if not isinstance(dto, GameOverEnter):
            raise TypeError(f"GameOverState는 GameOverEnter를 받는다: {dto!r}")
        print(f"game over: {dto.score}")
        return None

    def on_proc_every_frame(self, owner: Game) -> Transition[E_GAME_STATE] | None:
        return None


class GameStateMachine(StateMachine[Game, E_GAME_STATE]):
    STATES: ClassVar = {
        E_GAME_STATE.IDLE: IdleState,
        E_GAME_STATE.PLAYING: PlayingState,
        E_GAME_STATE.GAME_OVER: GameOverState,
    }
    INITIAL: ClassVar = E_GAME_STATE.IDLE

    def __init__(self, owner: Game) -> None:
        super().__init__(owner, self.STATES, self.INITIAL)
```

상태 머신마다 `StateMachine` 하위 클래스를 하나 두고, 상태 표와 초기 상태를 클래스 상수로 적는다. 이 표는 owner 인스턴스마다 달라지지 않는 정의이므로 owner의 생성자에 나열하지 않는다. 테스트처럼 한 번만 쓸 때는 `StateMachine(owner, states, initial)`을 바로 만들어도 된다.

정의 순서는 `Game → 상태들 → GameStateMachine`이다. 상태 클래스의 부모 `abState[Game, ...]`은 클래스를 정의할 때 평가되므로 `Game`이 먼저 있어야 한다. `Game.__init__`이 `GameStateMachine`을 쓰는 것은 실행 시점이라 순서와 상관없다. owner와 상태를 다른 모듈에 두고 owner를 `TYPE_CHECKING` 아래에서만 import한다면 `abState["Game", ...]`처럼 문자열로 적는다.

훅의 `owner` 인자 타입이 `Game`으로 정해져 pyright가 owner의 속성을 검사한다.

상태 바깥(입력 처리, 콜백 등)에서 전환하려면 `request()`를 쓴다.

```python
game.fsm.request(E_GAME_STATE.IDLE)
```

### frame loop

```python
while running:
    game.tick()
    time.sleep(1 / 60)
```

---

## API 요약

### `StateMachine[OwnerT, IdT]`

| 멤버 | 설명 |
|---|---|
| `StateMachine(owner, states, initial)` | `states`: 상태 id → factory. `initial`은 첫 `tick()`에서 진입 |
| `request(state_id, dto=None)` | 다음 `tick()`에 적용할 전환을 예약. 등록되지 않은 id면 `ValueError`, `on_leave` 안에서 부르면 `RuntimeError` |
| `tick()` | 예약된 전환 적용 → 현재 상태의 `on_proc_every_frame` 호출 |
| `current_id` | 현재 상태 id. 첫 `tick()` 전에는 `None` |

### `abState[OwnerT, IdT]`

| 훅 | 기본 동작 | 설명 |
|---|---|---|
| `on_enter(owner, dto) -> Transition \| None` | 아무것도 안 함 | 진입할 때 한 번. 같은 tick에 이어서 `on_proc_every_frame`이 불림 |
| `on_leave(owner) -> None` | 아무것도 안 함 | 나갈 때 한 번. 여기서 `request()`를 부르면 `RuntimeError` |
| `on_proc_every_frame(owner) -> Transition \| None` | 추상 | 이 상태인 동안 `tick()`마다 |

### `Transition[IdT]`

| 필드 | 설명 |
|---|---|
| `id` | 다음 상태 id |
| `dto: object` | 다음 상태의 `on_enter`에 넘길 데이터(frozen dataclass 권장). 기본값 `None` |
