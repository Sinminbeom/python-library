import bisect
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, ClassVar

from python_library.messaging.protocol.address import Address
from python_library.messaging.protocol.message import Message
from python_library.messaging.protocol.stream_codec import StreamCodec
from python_library.messaging.transport.delivery import Delivery
from python_library.messaging.transport.transport import ITransport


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


@dataclass(frozen=True)
class _Entry:
    entry_id: int
    fields: Mapping[str, str]
    delivery_count: int


class InMemoryBroker:
    """``InMemoryTransport`` 여러 개가 함께 쓰는 메모리 버스. 테스트에서 여러 인스턴스를 흉내 낼 때 쓴다.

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

    def read(
        self,
        address: str,
        group: str | None,
        consumer: str,
        max_count: int,
        deadline: float,
        claim_idle: timedelta,
    ) -> list[_Entry]:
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
        after_id: int,
        max_count: int,
    ) -> list[_Entry]:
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

    def acknowledge(self, address: str, group: str | None, entry_id: int) -> None:
        with self._lock:
            self._group(address, group).pending.pop(entry_id, None)

    def touch(
        self, address: str, group: str | None, entry_id: int, delivery_count: int
    ) -> bool:
        with self._lock:
            pending = self._current(address, group, entry_id, delivery_count)
            if pending is None:
                return False
            pending.delivered_at = self._clock()
            return True

    def release(
        self, address: str, group: str | None, entry_id: int, delivery_count: int
    ) -> None:
        with self._lock:
            pending = self._current(address, group, entry_id, delivery_count)
            if pending is not None:
                pending.released = True
                self._condition(address).notify_all()

    def discard(
        self, address: str, group: str | None, entry_id: int, delivery_count: int
    ) -> None:
        with self._lock:
            if self._current(address, group, entry_id, delivery_count) is not None:
                del self._group(address, group).pending[entry_id]

    def dead_letter(
        self,
        address: str,
        group: str | None,
        entry_id: int,
        delivery_count: int,
        dlq_address: str,
        fields: Mapping[str, str],
    ) -> None:
        with self._lock:
            if self._current(address, group, entry_id, delivery_count) is None:
                return
            self._append(dlq_address, fields)
            del self._group(address, group).pending[entry_id]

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
    ) -> list[_Entry]:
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
            taken.append(_Entry(entry_id, self._streams[address][entry_id], 1))

        return taken

    def _redeliver(
        self, address: str, state: _Group, entry_id: int, consumer: str
    ) -> _Entry:
        delivery_count = state.pending[entry_id].delivery_count + 1
        state.pending[entry_id] = _Pending(consumer, self._clock(), delivery_count)
        return _Entry(entry_id, self._streams[address][entry_id], delivery_count)

    # _take와 같은 식(delivered_at + claim_idle)으로 계산해야 경계에서 두 판단이 어긋나지 않는다.
    def _until_claimable(self, state: _Group, claim_idle: timedelta) -> float | None:
        if not state.pending:
            return None
        earliest = min(pending.delivered_at for pending in state.pending.values())
        return earliest + claim_idle.total_seconds() - self._clock()


class InMemoryTransport(ITransport):
    DEFAULT_CLAIM_IDLE: ClassVar[timedelta] = timedelta(seconds=30)
    DEFAULT_MAX_DELIVERIES: ClassVar[int] = 5

    def __init__(
        self,
        broker: InMemoryBroker,
        consumer: str,
        claim_idle: timedelta | None = None,
        max_deliveries: int | None = None,
    ) -> None:
        # 기본값을 여기서 정해야 하위 클래스가 바꾼 DEFAULT_* 상수가 반영된다.
        self._claim_idle = self.DEFAULT_CLAIM_IDLE if claim_idle is None else claim_idle
        self._max_deliveries = (
            self.DEFAULT_MAX_DELIVERIES if max_deliveries is None else max_deliveries
        )
        if self._claim_idle <= timedelta(0):
            raise ValueError("claim_idle must be positive")
        if self._max_deliveries < 1:
            raise ValueError("max_deliveries must be at least 1")
        self._broker = broker
        self._consumer = consumer
        self._recovery_lock = threading.Lock()
        self._recovery_cursors: dict[tuple[str, str | None], int] = {}
        self._recovered: set[tuple[str, str | None]] = set()

    def send(self, address: str, message: Message[Any]) -> None:
        fresh = message.model_copy(
            update={"envelope": message.envelope.model_copy(update={"attempt": 1})}
        )
        self._broker.append(address, StreamCodec.encode(fresh))

    def receive(
        self, address: str, group: str | None, max_count: int, timeout: timedelta
    ) -> list[Delivery]:
        if max_count < 1:
            raise ValueError("max_count must be at least 1")
        deadline = time.monotonic() + timeout.total_seconds()
        while True:
            entries = self._recover(address, group, max_count) or self._broker.read(
                address, group, self._consumer, max_count, deadline, self._claim_idle
            )
            if not entries:
                return []
            deliveries = self._to_deliveries(address, group, entries)
            if deliveries:
                return deliveries

    def ack(self, delivery: Delivery) -> None:
        entry_id, _ = self._parse_receipt(delivery.receipt)
        self._broker.acknowledge(delivery.address, delivery.group, entry_id)

    def touch(self, delivery: Delivery) -> bool:
        entry_id, delivery_count = self._parse_receipt(delivery.receipt)
        return self._broker.touch(
            delivery.address, delivery.group, entry_id, delivery_count
        )

    def release(self, delivery: Delivery) -> None:
        entry_id, delivery_count = self._parse_receipt(delivery.receipt)
        self._broker.release(delivery.address, delivery.group, entry_id, delivery_count)

    def reject(self, delivery: Delivery) -> None:
        entry_id, delivery_count = self._parse_receipt(delivery.receipt)
        self._dead_letter(
            delivery.address, delivery.group, entry_id, delivery_count, delivery.fields
        )

    def _recover(self, address: str, group: str | None, max_count: int) -> list[_Entry]:
        key = (address, group)
        # 여러 스레드가 같은 전송으로 처음 읽어도 복구한 메시지를 한 번씩만 돌려주도록 커서를 잠금 안에서 옮긴다.
        with self._recovery_lock:
            if key in self._recovered:
                return []
            entries = self._broker.recover(
                address,
                group,
                self._consumer,
                self._recovery_cursors.get(key, 0),
                max_count,
            )
            if len(entries) < max_count:
                self._recovered.add(key)
            if entries:
                self._recovery_cursors[key] = entries[-1].entry_id
            return entries

    def _to_deliveries(
        self, address: str, group: str | None, entries: list[_Entry]
    ) -> list[Delivery]:
        deliveries: list[Delivery] = []
        for entry in entries:
            # DLQ에서 몇 번 다시 시도할지는 운영자가 정한다. DLQ 주소에서 이 한도로 막으면 원본은 남아도 그 그룹은 다시 받지 못한다.
            if entry.delivery_count > self._max_deliveries and not Address.is_dlq(
                address
            ):
                # 이번 전달은 일어나지 않으므로 attempt에는 마지막으로 실제 전달된 횟수를 적는다.
                self._dead_letter(
                    address,
                    group,
                    entry.entry_id,
                    entry.delivery_count,
                    entry.fields,
                    counted_deliveries=entry.delivery_count - 1,
                )
                continue
            try:
                deliveries.append(
                    Delivery.from_fields(
                        address,
                        group,
                        f"{entry.entry_id}-{entry.delivery_count}",
                        entry.fields,
                        entry.delivery_count,
                    )
                )
            except ValueError:
                self._dead_letter(
                    address, group, entry.entry_id, entry.delivery_count, entry.fields
                )
        return deliveries

    def _dead_letter(
        self,
        address: str,
        group: str | None,
        entry_id: int,
        delivery_count: int,
        fields: Mapping[str, str],
        counted_deliveries: int | None = None,
    ) -> None:
        # DLQ를 읽다가 다시 DLQ로 옮기면 원래 출처가 덮이고 DLQ가 겹겹이 생긴다.
        # 원본은 그 DLQ 주소에 그대로 남으므로 처리를 끝낸 것으로만 표시한다.
        if Address.is_dlq(address):
            self._broker.discard(address, group, entry_id, delivery_count)
            return
        self._broker.dead_letter(
            address,
            group,
            entry_id,
            delivery_count,
            Address.dlq_for(address, group),
            StreamCodec.dead_letter(
                fields,
                address,
                group,
                delivery_count if counted_deliveries is None else counted_deliveries,
            ),
        )

    def _parse_receipt(self, receipt: str) -> tuple[int, int]:
        entry_id, delivery_count = receipt.split("-")
        return int(entry_id), int(delivery_count)
