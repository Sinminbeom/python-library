from python_library.messaging.protocol import E_MESSAGE_KIND, Envelope


def _new(**kwargs) -> Envelope:
    return Envelope.new(
        "test.greeting", 1, E_MESSAGE_KIND.COMMAND, "tester/host-a/0", **kwargs
    )


def test_new_starts_flow_when_correlation_id_is_missing():
    envelope = _new()

    assert envelope.correlation_id == envelope.id
    assert envelope.causation_id is None


def test_new_continues_flow_when_correlation_id_is_given():
    first = _new()

    second = _new(correlation_id=first.correlation_id)

    assert second.correlation_id == first.id


def test_new_ids_are_uuid7_in_creation_order():
    first = _new()
    second = _new()

    assert first.id.version == 7
    assert first.id < second.id
