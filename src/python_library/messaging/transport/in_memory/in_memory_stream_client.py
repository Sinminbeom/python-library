import bisect
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import ClassVar

from python_library.messaging.transport.stream_client import IStreamClient
from python_library.messaging.transport.stream_entry import StreamEntry


@dataclass
class _Pending:
    consumer: str
    delivered_at: float
    delivery_count: int = 1
    released: bool = False


@dataclass
class _Group:
    last_delivered_id: int = 0
    pending: dict[int, _Pending] = field(default_factory=dict)


class InMemoryStreamClient(IStreamClient):
    """여러 전송 객체가 함께 쓰는 메모리 버스. 테스트에서 여러 인스턴스를 흉내 낼 때 쓴다.

    ``clock``은 회수 대기 시간을 잴 때만 쓰는 테스트용 인자다. 가짜 시계를 넣으면 기다리지 않는 receive(``timeout=0``)로 회수를 확인할 수 있다.
    가짜 시계를 움직여도 이미 기다리고 있는 receive는 깨어나지 않는다.
    새 그룹은 주소에 남아 있는 메시지를 처음부터 받는다.
    ack한 항목도 지우지 않는다. 주소의 항목을 원본 그대로 확인할 수 있어야 하기 때문이다(``entries()``).
    """

    MIN_WAIT_SECONDS: ClassVar[float] = 0.001

    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        self._clock = time.monotonic if clock is None else clock
        # 넣어 준 시계는 실제 시간과 따로 움직이는 테스트용 가짜 시계로 본다.
        self._real_clock = clock is None
        self._lock = threading.Lock()
        self._conditions: dict[str, threading.Condition] = {}
        self._streams: dict[str, dict[int, dict[str, str]]] = {}
        self._entry_ids: dict[str, list[int]] = {}
        self._groups: dict[tuple[str, str | None], _Group] = {}
        self._last_id = 0

    def append(self, address: str, fields: Mapping[str, str]) -> None:
        with self._lock:
            self._append(address, fields)

    def entries(self, address: str) -> list[dict[str, str]]:
        """주소에 쌓인 필드를 그룹 상태와 상관없이 그대로 돌려준다. 코덱을 거치지 않고 확인할 때 쓴다."""
        with self._lock:
            return [dict(fields) for fields in self._streams.get(address, {}).values()]

    def fetch(
        self,
        address: str,
        group: str | None,
        consumer: str,
        max_count: int,
        claim_idle: timedelta,
        wait: timedelta,
    ) -> list[StreamEntry]:
        deadline = time.monotonic() + wait.total_seconds()
        with self._lock:
            condition = self._condition(address)
            state = self._group(address, group)
            while True:
                taken = self._take(address, state, consumer, max_count, claim_idle)
                if taken:
                    return taken
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return []
                # 시간이 지나 넘겨받을 수 있게 된 메시지는 append가 깨워 주지 않으므로 그 시점까지만 기다린다.
                # 가짜 시계는 실제 시간이 흘러도 움직이지 않아 그 시점이 오지 않으므로, 실제 시계일 때만 대기를 줄인다.
                until_claimable = self._until_claimable(state, claim_idle)
                if until_claimable is not None and self._real_clock:
                    # 부동소수점 오차로 아직 넘겨받을 수 없는데 남은 시간이 0 이하로 나오면 빈 루프를 돌게 되므로 최솟값을 둔다.
                    remaining = min(
                        remaining, max(until_claimable, self.MIN_WAIT_SECONDS)
                    )
                # Condition.wait는 threading.TIMEOUT_MAX보다 긴 시간을 받으면 OverflowError를 던진다.
                condition.wait(min(remaining, threading.TIMEOUT_MAX))

    def recover(
        self,
        address: str,
        group: str | None,
        consumer: str,
        after: str | None,
        max_count: int,
    ) -> list[StreamEntry]:
        after_id = 0 if after is None else int(after)
        with self._lock:
            state = self._group(address, group)
            own = [
                entry_id
                for entry_id in sorted(state.pending)
                if entry_id > after_id and state.pending[entry_id].consumer == consumer
            ]
            return [
                self._redeliver(address, state, entry_id, consumer)
                for entry_id in own[:max_count]
            ]

    def acknowledge(self, address: str, group: str | None, entry_id: str) -> None:
        with self._lock:
            self._group(address, group).pending.pop(int(entry_id), None)

    def touch(
        self, address: str, group: str | None, entry_id: str, delivery_count: int
    ) -> bool:
        with self._lock:
            pending = self._current(address, group, int(entry_id), delivery_count)
            if pending is None:
                return False
            pending.delivered_at = self._clock()
            return True

    def release(
        self, address: str, group: str | None, entry_id: str, delivery_count: int
    ) -> None:
        with self._lock:
            pending = self._current(address, group, int(entry_id), delivery_count)
            if pending is not None:
                pending.released = True
                self._condition(address).notify_all()

    def discard(
        self, address: str, group: str | None, entry_id: str, delivery_count: int
    ) -> None:
        with self._lock:
            if self._current(address, group, int(entry_id), delivery_count) is not None:
                del self._group(address, group).pending[int(entry_id)]

    def dead_letter(
        self,
        address: str,
        group: str | None,
        entry_id: str,
        delivery_count: int,
        dlq_address: str,
        fields: Mapping[str, str],
    ) -> None:
        with self._lock:
            if self._current(address, group, int(entry_id), delivery_count) is None:
                return
            self._append(dlq_address, fields)
            del self._group(address, group).pending[int(entry_id)]

    def _append(self, address: str, fields: Mapping[str, str]) -> None:
        self._last_id += 1
        self._streams.setdefault(address, {})[self._last_id] = dict(fields)
        self._entry_ids.setdefault(address, []).append(self._last_id)
        self._condition(address).notify_all()

    def _condition(self, address: str) -> threading.Condition:
        condition = self._conditions.get(address)
        if condition is None:
            condition = self._conditions[address] = threading.Condition(self._lock)
        return condition

    def _group(self, address: str, group: str | None) -> _Group:
        return self._groups.setdefault((address, group), _Group())

    def _current(
        self, address: str, group: str | None, entry_id: int, delivery_count: int
    ) -> _Pending | None:
        # release한 전달은 이미 그룹에 돌려준 것이므로, 그 뒤의 touch, release, reject는 아무것도 하지 않는다.
        pending = self._group(address, group).pending.get(entry_id)
        if (
            pending is None
            or pending.delivery_count != delivery_count
            or pending.released
        ):
            return None
        return pending

    def _take(
        self,
        address: str,
        state: _Group,
        consumer: str,
        max_count: int,
        claim_idle: timedelta,
    ) -> list[StreamEntry]:
        now = self._clock()
        claimable = [
            entry_id
            for entry_id, pending in sorted(state.pending.items())
            if pending.released
            or pending.delivered_at + claim_idle.total_seconds() <= now
        ]
        taken = [
            self._redeliver(address, state, entry_id, consumer)
            for entry_id in claimable[:max_count]
        ]

        entry_ids = self._entry_ids.get(address, [])
        start = bisect.bisect_right(entry_ids, state.last_delivered_id)
        for entry_id in entry_ids[start : start + max_count - len(taken)]:
            state.last_delivered_id = entry_id
            state.pending[entry_id] = _Pending(consumer, now)
            taken.append(
                StreamEntry(str(entry_id), self._streams[address][entry_id], 1)
            )

        return taken

    def _redeliver(
        self, address: str, state: _Group, entry_id: int, consumer: str
    ) -> StreamEntry:
        delivery_count = state.pending[entry_id].delivery_count + 1
        state.pending[entry_id] = _Pending(consumer, self._clock(), delivery_count)
        return StreamEntry(
            str(entry_id), self._streams[address][entry_id], delivery_count
        )

    # _take와 같은 식(delivered_at + claim_idle)으로 계산해야 경계에서 두 판단이 어긋나지 않는다.
    def _until_claimable(self, state: _Group, claim_idle: timedelta) -> float | None:
        if not state.pending:
            return None
        earliest = min(pending.delivered_at for pending in state.pending.values())
        return earliest + claim_idle.total_seconds() - self._clock()
