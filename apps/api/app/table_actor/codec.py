"""Validated private persistence codec for authoritative poker state."""

from dataclasses import fields, is_dataclass
from enum import Enum
from typing import Any

from app.poker.model import (
    ActiveHand,
    Card,
    HandPlayer,
    HandResult,
    PlayerAmount,
    PotResult,
    RefundTier,
    SeatedPlayer,
    TableState,
)

from .model import CommandOutcome

SCHEMA_VERSION = 1
_TYPES = {
    value.__name__: value
    for value in (
        ActiveHand,
        Card,
        HandPlayer,
        HandResult,
        PlayerAmount,
        PotResult,
        RefundTier,
        SeatedPlayer,
        TableState,
        CommandOutcome,
    )
}


def encode(value: object) -> object:
    if is_dataclass(value):
        return {
            "_type": type(value).__name__,
            **{field.name: encode(getattr(value, field.name)) for field in fields(value)},
        }
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, tuple):
        return [encode(item) for item in value]
    if value is None or type(value) in (str, int, bool):
        return value
    raise TypeError(f"unsupported persistence value: {type(value).__name__}")


def decode(value: object) -> Any:
    if isinstance(value, list):
        return tuple(decode(item) for item in value)
    if isinstance(value, dict):
        name = value.get("_type")
        if not isinstance(name, str) or name not in _TYPES:
            raise ValueError("unknown persisted object type")
        cls = _TYPES[name]
        expected = {field.name for field in fields(cls)}
        supplied = set(value) - {"_type"}
        if cls is CommandOutcome:
            value = {"wallet_balance": None, "stack": None, **value}
            supplied = set(value) - {"_type"}
        if supplied != expected:
            raise ValueError("persisted object fields do not match schema")
        decoded = {key: decode(item) for key, item in value.items() if key != "_type"}
        # Enum fields are reconstructed explicitly; NewType values remain strings at runtime.
        from app.poker.model import ActionKind, CompletionReason, HandPhase, Rank, Suit

        from .model import OutcomeCode

        if cls is Card:
            decoded["rank"] = Rank(decoded["rank"])
            decoded["suit"] = Suit(decoded["suit"])
        elif cls is ActiveHand:
            decoded["phase"] = HandPhase(decoded["phase"])
        elif cls is HandPlayer and decoded["last_action"] is not None:
            decoded["last_action"] = ActionKind(decoded["last_action"])
        elif cls is HandResult:
            decoded["reason"] = CompletionReason(decoded["reason"])
        elif cls is CommandOutcome:
            decoded["code"] = OutcomeCode(decoded["code"])
        return cls(**decoded)
    if value is None or type(value) in (str, int, bool):
        return value
    raise ValueError("invalid persisted JSON value")


def decode_table(value: object) -> TableState:
    result = decode(value)
    if not isinstance(result, TableState):
        raise ValueError("persisted value is not a table state")
    return result


def decode_outcome(value: object) -> CommandOutcome:
    result = decode(value)
    if not isinstance(result, CommandOutcome):
        raise ValueError("persisted value is not a command outcome")
    return result
