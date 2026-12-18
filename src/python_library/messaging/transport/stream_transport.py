import threading
import time
from collections.abc import Mapping
from datetime import timedelta
from typing import Any, ClassVar

from python_library.messaging.protocol.address import Address
from python_library.messaging.protocol.message import Message
from python_library.messaging.protocol.stream_codec import StreamCodec
from python_library.messaging.transport.delivery import Delivery
from python_library.messaging.transport.stream_client import IStreamClient
from python_library.messaging.transport.stream_entry import StreamEntry
from python_library.messaging.transport.transport import ITransport


class StreamTransport(ITransport):
    """전송 계약의 규칙을 지키고, 브로커 명령은 ``IStreamClient``에 맡긴다. 보통은 ``TransportFactory``로 만든다."""

    DEFAULT_CLAIM_IDLE: ClassVar[timedelta] = timedelta(seconds=30)
    DEFAULT_MAX_DELIVERIES: ClassVar[int] = 5

    def __init__(
        self,
        client: IStreamClient,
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
        self._client = client
        self._consumer = consumer
        self._recovery_lock = threading.Lock()
        self._recovery_cursors: dict[tuple[str, str | None], str] = {}
        self._recovered: set[tuple[str, str | None]] = set()

    def send(self, address: str, message: Message[Any]) -> None:
        fresh = message.model_copy(
            update={"envelope": message.envelope.model_copy(update={"attempt": 1})}
        )
        self._client.append(address, StreamCodec.encode(fresh))

    def receive(
        self, address: str, group: str | None, max_count: int, timeout: timedelta
    ) -> list[Delivery]:
        if max_count < 1:
            raise ValueError("max_count must be at least 1")
        started = time.monotonic()
        while True:
            # 남은 시간을 마감 시각에서 거꾸로 만들면 timeout이 timedelta.max일 때 넘치므로 timeout에서 흐른 시간을 뺀다.
            # 먼저 비교하는 것은 timedelta.min에 가까운 timeout에서 빼기가 넘치지 않게 하기 위해서다.
            elapsed = timedelta(seconds=time.monotonic() - started)
            remaining = timeout - elapsed if timeout > elapsed else timedelta(0)
            entries = self._recover(address, group, max_count) or self._client.fetch(
                address, group, self._consumer, max_count, self._claim_idle, remaining
            )
            if not entries:
                return []
            deliveries = self._to_deliveries(address, group, entries)
            if deliveries:
                return deliveries

    def ack(self, delivery: Delivery) -> None:
        entry_id, _ = self._parse_receipt(delivery.receipt)
        self._client.acknowledge(delivery.address, delivery.group, entry_id)

    def touch(self, delivery: Delivery) -> bool:
        entry_id, delivery_count = self._parse_receipt(delivery.receipt)
        return self._client.touch(
            delivery.address, delivery.group, entry_id, delivery_count
        )

    def release(self, delivery: Delivery) -> None:
        entry_id, delivery_count = self._parse_receipt(delivery.receipt)
        self._client.release(delivery.address, delivery.group, entry_id, delivery_count)

    def reject(self, delivery: Delivery) -> None:
        entry_id, delivery_count = self._parse_receipt(delivery.receipt)
        self._dead_letter(
            delivery.address, delivery.group, entry_id, delivery_count, delivery.fields
        )

    def _recover(
        self, address: str, group: str | None, max_count: int
    ) -> list[StreamEntry]:
        key = (address, group)
        # 여러 스레드가 같은 전송으로 처음 읽어도 복구한 메시지를 한 번씩만 돌려주도록 커서를 잠금 안에서 옮긴다.
        with self._recovery_lock:
            if key in self._recovered:
                return []
            entries = self._client.recover(
                address,
                group,
                self._consumer,
                self._recovery_cursors.get(key),
                max_count,
            )
            if len(entries) < max_count:
                self._recovered.add(key)
            if entries:
                self._recovery_cursors[key] = entries[-1].entry_id
            return entries

    def _to_deliveries(
        self, address: str, group: str | None, entries: list[StreamEntry]
    ) -> list[Delivery]:
        deliveries: list[Delivery] = []
        for entry in entries:
            if entry.fields is None:
                continue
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
                        f"{entry.entry_id}/{entry.delivery_count}",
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
        entry_id: str,
        delivery_count: int,
        fields: Mapping[str, str],
        counted_deliveries: int | None = None,
    ) -> None:
        # DLQ를 읽다가 다시 DLQ로 옮기면 원래 출처가 덮이고 DLQ가 겹겹이 생긴다.
        # 원본은 그 DLQ 주소에 그대로 남으므로 처리를 끝낸 것으로만 표시한다.
        if Address.is_dlq(address):
            self._client.discard(address, group, entry_id, delivery_count)
            return
        self._client.dead_letter(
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

    def _parse_receipt(self, receipt: str) -> tuple[str, int]:
        # 항목 ID에 '-'가 들어가는 브로커가 있어(Redis 스트림 ID) 마지막 '/'로 나눈다.
        entry_id, delivery_count = receipt.rsplit("/", 1)
        return entry_id, int(delivery_count)
