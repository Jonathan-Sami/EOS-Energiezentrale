"""Decide the heat pump grid lock from the EOS plan (tariff-independent, HA-free).

EOS plans the heat pump hour by hour as ``heat-pump1_planned_electric_w`` (average watts over
the hour; the heat pump runs a duty cycle within it). A planned power above a small floor means
EOS wants the heat pump to run this hour — the same role the HEMS grid hours played. The bridge
turns the answer into the Smart-Grid option (grid lock) of the Luxtronik; this module only reads
the plan and never touches Home Assistant, so it is checked on its own.
"""
from datetime import datetime

ELECTRIC_KEY = 'heat-pump1_planned_electric_w'
# Below this average the plan means "not this hour" (sensor noise, trickle, rounding).
DEFAULT_FLOOR_W = 50.0


def _floor_hour(value: datetime) -> datetime:
    return value.replace(minute=0, second=0, microsecond=0)


def planned_electric_w(data, now, key=ELECTRIC_KEY):
    """The planned electric watts of the hour ``now`` falls in, or None when the plan has none.

    ``data`` is the per-hour dict of an EOS solution/prediction (ISO hour keys, timezone-aware).
    A naive key or a plan without the hour gives None; the caller then holds the last lock.
    """
    if not isinstance(data, dict) or now.tzinfo is None or now.utcoffset() is None:
        return None
    target = _floor_hour(now)
    for stamp, row in data.items():
        try:
            hour = datetime.fromisoformat(stamp)
        except (TypeError, ValueError):
            continue
        if hour.tzinfo is None or hour.utcoffset() is None:
            continue
        if _floor_hour(hour.astimezone(target.tzinfo)) == target and isinstance(row, dict):
            value = row.get(key)
            return float(value) if value is not None else None
    return None


def should_heat(data, now, floor_w=DEFAULT_FLOOR_W):
    """True when EOS plans the heat pump to run this hour, False when it locks it, None with no plan.

    None is deliberate: without a fresh plan the bridge keeps the last grid lock rather than
    guessing, so a dead EOS neither freezes the house by locking nor ignores the plan by freeing.
    """
    watts = planned_electric_w(data, now)
    if watts is None:
        return None
    return watts > floor_w
