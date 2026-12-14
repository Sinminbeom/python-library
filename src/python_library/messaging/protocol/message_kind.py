from enum import StrEnum


class E_MESSAGE_KIND(StrEnum):
    EVENT = "event"
    COMMAND = "command"
    REQUEST = "request"
    REPLY = "reply"
