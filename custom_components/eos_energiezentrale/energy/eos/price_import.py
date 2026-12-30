"""Build the ElecPriceImport feed of EOS from the user's own price sensor.

The sensor carries the current gross price in its state and the hourly future
prices in an attribute (Tibber-style: ``{'2026-12-30T14:00:00+01:00': 0.3143}``).
The prices are gross — grid fee, levies and taxes are already in them — so EOS
gets them as they are and adds no fee and no VAT (like the Tibber path).

No Home Assistant access here; the bridge reads the state and calls these.
"""
from datetime import datetime, timedelta
import json
import re
from typing import Any, Optional

# One hour is the interval EOS imports; a price series shorter than a planning day is still fed.
INTERVAL = '1:00:00'
# The attribute that holds the hourly prices when none was chosen.
DEFAULT_ATTRIBUTE = 'prices'
# A price above this (in the sensor's own unit, ct/kWh or EUR/kWh) is a broken sensor, not a price.
PRICE_MAX = 200.0
ISO_HOUR = re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:00(:00)?')


def _number(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # NaN is not a price


def _hours(raw: dict, now: datetime) -> list[tuple[datetime, float]]:
    """Full hours of the sensor, from the hour of ``now`` on, ending at the first gap."""
    known: dict[datetime, float] = {}
    for stamp, value in raw.items():
        stamp = str(stamp)
        if not ISO_HOUR.match(stamp):
            continue
        try:
            when = datetime.fromisoformat(stamp)
        except ValueError:
            continue
        price = _number(value)
        if when.minute or when.second or price is None:
            continue
        known[when.replace(minute=0, second=0, microsecond=0)] = price
    start = now.replace(minute=0, second=0, microsecond=0)
    hours: list[tuple[datetime, float]] = []
    while start in known:
        hours.append((start, known[start]))
        start = start + timedelta(hours=1)
    return hours


def feed_from_state(attributes: dict, attribute: Optional[str] = None,
                    now: Optional[datetime] = None) -> Optional[dict]:
    """The import of EOS for the sensor's prices, or None when the sensor gives none.

    Prices per kWh become prices per Wh (EOS stores amount per Wh); the currency of the
    sensor (ct or EUR) stays as it is, like every other price the user enters.

    Returns ``{'import_json': str, 'hours': int, 'start': str}`` where ``import_json`` is
    the value of ``elecprice.elecpriceimport.import_json`` and ``hours`` the number of
    hourly prices it holds.
    """
    now = now or datetime.now().astimezone()
    raw = attributes.get(attribute or DEFAULT_ATTRIBUTE)
    if not isinstance(raw, dict) or not raw:
        return None
    hours = _hours(raw, now)
    if not hours:
        return None
    values = [price for _, price in hours]
    if any(price > PRICE_MAX for price in values):
        return None
    payload = {'start_datetime': hours[0][0].isoformat(), 'interval': INTERVAL,
               'elecprice_marketprice_wh': [round(price / 1000.0, 10) for price in values]}
    return {'import_json': json.dumps(payload), 'hours': len(hours), 'start': hours[0][0].isoformat()}
