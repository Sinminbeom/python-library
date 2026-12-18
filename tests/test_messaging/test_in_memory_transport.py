import time
from datetime import timedelta

from python_library.messaging.protocol import Address
from python_library.messaging.transport import (
    InMemoryStreamClient,
    InMemoryTransportInfoFactory,
    ITransport,
    StreamTransport,
    TransportFactory,
)

ADDRESS = Address.command("greeter")
GROUP = "greeter"
NO_WAIT = timedelta(0)
CLAIM_IDLE = timedelta(seconds=30)


class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _transport(
    client: InMemoryStreamClient, consumer: str, claim_idle: timedelta | None = None
) -> ITransport:
    factory = TransportFactory(InMemoryTransportInfoFactory(client), claim_idle)
    return factory.create_transport(consumer)


def _ids(deliveries):
    return [delivery.envelope.id for delivery in deliveries]


# 아래는 계약보다 강한 보장이다. 계약은 claim_idle 뒤 재전달과 DLQ 최소 한 번만 요구하지만, 메모리 전송은 즉시 복구하고 DLQ에 한 번만 넣는다.
def test_restarted_consumer_gets_own_pending_messages_at_once(make_message):
    client = InMemoryStreamClient(_FakeClock())
    before_restart = _transport(client, "greeter/host-a/0")
    message = make_message()
    before_restart.send(ADDRESS, message)
    before_restart.receive(ADDRESS, GROUP, 10, NO_WAIT)

    after_restart = _transport(client, "greeter/host-a/0")

    assert _ids(after_restart.receive(ADDRESS, GROUP, 10, NO_WAIT)) == [
        message.envelope.id
    ]
    # 복구는 처음 읽을 때 한 번뿐이다. 매번 돌려주면 처리 중인 메시지를 다시 받게 된다.
    assert after_restart.receive(ADDRESS, GROUP, 10, NO_WAIT) == []
    other = _transport(client, "greeter/host-b/0")
    assert other.receive(ADDRESS, GROUP, 10, NO_WAIT) == []


def test_restarted_consumer_recovers_pending_messages_beyond_max_count(make_message):
    client = InMemoryStreamClient(_FakeClock())
    before_restart = _transport(client, "greeter/host-a/0")
    messages = [make_message(str(i)) for i in range(3)]
    for message in messages:
        before_restart.send(ADDRESS, message)
    before_restart.receive(ADDRESS, GROUP, 10, NO_WAIT)

    after_restart = _transport(client, "greeter/host-a/0")
    batches = [after_restart.receive(ADDRESS, GROUP, 2, NO_WAIT) for _ in range(3)]

    assert [len(batch) for batch in batches] == [2, 1, 0]
    assert _ids(batches[0] + batches[1]) == [m.envelope.id for m in messages]


def test_reject_twice_moves_message_to_dlq_once(make_message):
    client = InMemoryStreamClient(_FakeClock())
    transport = _transport(client, "greeter/host-a/0")
    transport.send(ADDRESS, make_message())
    [delivery] = transport.receive(ADDRESS, GROUP, 10, NO_WAIT)

    transport.reject(delivery)
    transport.reject(delivery)

    assert len(client.entries(Address.dlq(GROUP))) == 1


def test_reject_after_another_consumer_claimed_leaves_dlq_empty(make_message):
    clock = _FakeClock()
    client = InMemoryStreamClient(clock)
    slow = _transport(client, "greeter/host-a/0", CLAIM_IDLE)
    claimer = _transport(client, "greeter/host-b/0", CLAIM_IDLE)
    slow.send(ADDRESS, make_message())
    [stale] = slow.receive(ADDRESS, GROUP, 10, NO_WAIT)
    clock.now += CLAIM_IDLE.total_seconds()
    [claimed] = claimer.receive(ADDRESS, GROUP, 10, NO_WAIT)

    slow.reject(stale)
    claimer.ack(claimed)

    assert client.entries(Address.dlq(GROUP)) == []


def test_reject_after_release_leaves_dlq_empty(make_message):
    client = InMemoryStreamClient(_FakeClock())
    transport = _transport(client, "greeter/host-a/0")
    transport.send(ADDRESS, make_message())
    [delivery] = transport.receive(ADDRESS, GROUP, 10, NO_WAIT)

    transport.release(delivery)
    transport.reject(delivery)

    assert client.entries(Address.dlq(GROUP)) == []


def test_waiting_receive_returns_when_message_becomes_claimable(make_message):
    client = InMemoryStreamClient()
    claim_idle = timedelta(milliseconds=50)
    crashed = _transport(client, "greeter/host-a/0", claim_idle)
    survivor = _transport(client, "greeter/host-b/0", claim_idle)
    message = make_message()
    crashed.send(ADDRESS, message)
    crashed.receive(ADDRESS, GROUP, 10, timedelta(0))

    started = time.monotonic()
    deliveries = survivor.receive(ADDRESS, GROUP, 10, timedelta(seconds=10))

    assert [delivery.envelope.id for delivery in deliveries] == [message.envelope.id]
    assert time.monotonic() - started < 5


def test_subclass_default_max_deliveries_is_used(make_message):
    class _NoRetryTransport(StreamTransport):
        DEFAULT_MAX_DELIVERIES = 1

    transport = _NoRetryTransport(InMemoryStreamClient(), "greeter/host-a/0")
    transport.send(ADDRESS, make_message())
    [delivery] = transport.receive(ADDRESS, GROUP, 10, timedelta(0))
    transport.release(delivery)

    assert transport.receive(ADDRESS, GROUP, 10, timedelta(0)) == []
