import time
from datetime import timedelta

from python_library.messaging.protocol import Address
from python_library.messaging.transport import InMemoryBroker, InMemoryTransport

ADDRESS = Address.command("greeter")
GROUP = "greeter"


def test_waiting_receive_returns_when_message_becomes_claimable(make_message):
    broker = InMemoryBroker()
    claim_idle = timedelta(milliseconds=50)
    crashed = InMemoryTransport(broker, "greeter/host-a/0", claim_idle)
    survivor = InMemoryTransport(broker, "greeter/host-b/0", claim_idle)
    message = make_message()
    crashed.send(ADDRESS, message)
    crashed.receive(ADDRESS, GROUP, 10, timedelta(0))

    started = time.monotonic()
    deliveries = survivor.receive(ADDRESS, GROUP, 10, timedelta(seconds=10))

    assert [delivery.envelope.id for delivery in deliveries] == [message.envelope.id]
    assert time.monotonic() - started < 5


def test_subclass_default_max_deliveries_is_used(make_message):
    class _NoRetryTransport(InMemoryTransport):
        DEFAULT_MAX_DELIVERIES = 1

    transport = _NoRetryTransport(InMemoryBroker(), "greeter/host-a/0")
    transport.send(ADDRESS, make_message())
    [delivery] = transport.receive(ADDRESS, GROUP, 10, timedelta(0))
    transport.release(delivery)

    assert transport.receive(ADDRESS, GROUP, 10, timedelta(0)) == []
