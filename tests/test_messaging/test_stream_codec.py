import math
from datetime import UTC, datetime

import pytest
from pydantic import BaseModel, ConfigDict, Field, Json, computed_field

from python_library.messaging.protocol import (
    E_MESSAGE_KIND,
    Envelope,
    Message,
    StreamCodec,
)


def test_decode_restores_encoded_message(make_message):
    message = make_message("hello")
    envelope = Envelope.new(
        "test.greeting",
        1,
        E_MESSAGE_KIND.REQUEST,
        "tester/host-a/0",
        target="greeter",
        correlation_id=message.envelope.id,
        causation_id=message.envelope.id,
        reply_to="inbox.tester/host-a/0",
        partition_key="session-01",
        deadline=datetime(2026, 12, 14, 5, 0, 30, tzinfo=UTC),
        traceparent="00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01",
    )
    original = Message(envelope=envelope, payload=message.payload)

    decoded = StreamCodec.decode(StreamCodec.encode(original), type(message.payload))

    assert decoded == original


def test_encode_writes_strings_and_omits_empty_fields(make_message):
    fields = StreamCodec.encode(make_message())

    assert all(isinstance(value, str) for value in fields.values())
    assert "reply_to" not in fields
    assert fields["kind"] == "command"
    assert fields["specversion"] == "1"


def test_decode_ignores_fields_added_by_newer_version(make_message):
    message = make_message()
    fields = StreamCodec.encode(message) | {"added_in_next_version": "x"}

    assert StreamCodec.decode(fields, type(message.payload)) == message


def test_decode_envelope_does_not_need_payload_type(make_message):
    message = make_message()

    assert StreamCodec.decode_envelope(StreamCodec.encode(message)) == message.envelope


class _RenamedFields(BaseModel):
    file_path: str = Field(alias="filePath")


def test_decode_restores_payload_with_field_alias(make_message):
    envelope = make_message().envelope
    original = Message(envelope=envelope, payload=_RenamedFields(filePath="raw/a.pcap"))

    assert StreamCodec.decode(StreamCodec.encode(original), _RenamedFields) == original


class _AliasOnlyOnOutput(BaseModel):
    model_config = ConfigDict(validate_by_name=True, validate_by_alias=False)

    file_path: str = Field(alias="filePath")


def test_decode_restores_payload_whose_model_validates_by_name_only(make_message):
    envelope = make_message().envelope
    original = Message(
        envelope=envelope, payload=_AliasOnlyOnOutput.model_validate({"file_path": "a"})
    )

    assert (
        StreamCodec.decode(StreamCodec.encode(original), _AliasOnlyOnOutput) == original
    )


class _SerializationAliasOnly(BaseModel):
    file_path: str = Field(serialization_alias="filePath")


def test_encode_rejects_payload_it_cannot_read_back(make_message):
    envelope = make_message().envelope
    message = Message(envelope=envelope, payload=_SerializationAliasOnly(file_path="a"))

    with pytest.raises(ValueError):
        StreamCodec.encode(message)


class _DerivedFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    raw: Json[list[int]]

    @computed_field
    @property
    def total(self) -> int:
        return sum(self.raw)


def test_decode_restores_payload_with_json_and_computed_fields(make_message):
    envelope = make_message().envelope
    original = Message(
        envelope=envelope, payload=_DerivedFields.model_validate({"raw": "[1, 2]"})
    )

    assert StreamCodec.decode(StreamCodec.encode(original), _DerivedFields) == original


@pytest.mark.parametrize(
    "unsupported",
    [
        {"specversion": str(Envelope.SPEC_VERSION + 1)},
        {"specversion": "0"},
        {"attempt": "0"},
        {"content_type": "application/msgpack"},
    ],
    ids=["newer_specversion", "zero_specversion", "zero_attempt", "content_type"],
)
def test_decode_envelope_rejects_unsupported_format(make_message, unsupported):
    fields = StreamCodec.encode(make_message()) | unsupported

    with pytest.raises(ValueError):
        StreamCodec.decode_envelope(fields)


def test_encode_rejects_content_type_other_than_json(make_message):
    message = make_message()
    labelled = message.model_copy(
        update={
            "envelope": message.envelope.model_copy(
                update={"content_type": "application/msgpack"}
            )
        }
    )

    with pytest.raises(ValueError):
        StreamCodec.encode(labelled)


def test_dead_letter_drops_previous_origin_group_when_group_is_missing():
    previous = {
        StreamCodec.ORIGIN_ADDRESS_FIELD: "cmd.greeter",
        StreamCodec.ORIGIN_GROUP_FIELD: "greeter",
    }

    dead = StreamCodec.dead_letter(previous, "inbox.gateway/host-a/0", None, 1)

    assert dead[StreamCodec.ORIGIN_ADDRESS_FIELD] == "inbox.gateway/host-a/0"
    assert StreamCodec.ORIGIN_GROUP_FIELD not in dead


@pytest.mark.parametrize(
    ("received", "expected"),
    [
        ("1", "3"),
        ("1.0", "3"),
        (None, None),
        ("not-a-number", "not-a-number"),
        ("\u0663", "\u0663"),
    ],
    ids=["int", "integral_float", "missing", "not_number", "non_ascii_digit"],
)
def test_dead_letter_adds_redeliveries_to_attempt_it_can_read(received, expected):
    fields = {} if received is None else {StreamCodec.ATTEMPT_FIELD: received}

    dead = StreamCodec.dead_letter(fields, "cmd.greeter", "greeter", delivery_count=3)

    assert dead.get(StreamCodec.ATTEMPT_FIELD) == expected


def test_decode_without_payload_field_raises_value_error(make_message):
    message = make_message()
    fields = StreamCodec.encode(message)
    del fields[StreamCodec.PAYLOAD_FIELD]

    with pytest.raises(ValueError):
        StreamCodec.decode(fields, type(message.payload))


class _Reading(BaseModel):
    model_config = ConfigDict(ser_json_inf_nan="constants")

    value: float


def test_decode_restores_nan_when_model_writes_it_as_constant(make_message):
    message = Message(
        envelope=make_message().envelope, payload=_Reading(value=math.nan)
    )

    decoded = StreamCodec.decode(StreamCodec.encode(message), _Reading)

    assert math.isnan(decoded.payload.value)
