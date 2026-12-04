from dataclasses import dataclass
from datetime import timedelta
from enum import Enum


MAX_DELIVERIES = 3
MIN_MINUTES = 5


class TAAction(str, Enum):
    WAIT = "wait"
    STOP = "stop"
    TAKEOVER = "takeover"
    RETURN = "return"
    MOVE = "move"


@dataclass(frozen=True)
class Slot:
    position: int
    operator_id: int | None
    available: bool = True


def validate_minutes(value):
    if type(value) is not int or value < MIN_MINUTES:
        raise ValueError("Informe minutos inteiros, com mínimo de 5.")
    return value


def deadline(delivered_at, minutes):
    return delivered_at + timedelta(minutes=validate_minutes(minutes))


def next_slot(slots, current_operator_id, current_position, same_revision):
    ordered = sorted(slots, key=lambda slot: slot.position)
    if not ordered:
        return None
    if same_revision:
        matches = [
            i for i, slot in enumerate(ordered)
            if slot.position == current_position
            and slot.operator_id == current_operator_id
        ]
    else:
        matches = [
            i for i, slot in enumerate(ordered)
            if slot.operator_id == current_operator_id
        ]
    if len(matches) != 1:
        return None
    return ordered[(matches[0] + 1) % len(ordered)]


def decide_ta(
    *, sensitive, manually_protected, still_owned, attended,
    cycle_open, ta_enabled, takeover_required, now, due_at,
    deliveries, target_id, target_available, current_operator_id,
):
    if sensitive or manually_protected or not still_owned or attended:
        return TAAction.STOP
    if not cycle_open or not ta_enabled:
        return TAAction.WAIT
    if takeover_required:
        return TAAction.TAKEOVER
    if due_at is None or now < due_at:
        return TAAction.WAIT
    if deliveries >= MAX_DELIVERIES:
        return TAAction.RETURN
    if target_available is not None and (
        not target_available or target_id is None
        or target_id == current_operator_id
    ):
        return TAAction.RETURN
    return TAAction.MOVE
