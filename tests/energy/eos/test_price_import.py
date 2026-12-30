"""The sensor tariff feeds EOS hourly gross prices; only clean consecutive hours pass."""
from datetime import datetime, timedelta, timezone
import json

from custom_components.eos_energiezentrale.energy.eos.price_import import feed_from_state

NOW = datetime(2026, 12, 18, 14, 23, tzinfo=timezone(timedelta(hours=1)))


def prices(start, values):
    return {(start + timedelta(hours=index)).isoformat(): value for index, value in enumerate(values)}


def test_the_hours_from_now_on_become_the_import_of_eos():
    raw = prices(NOW.replace(minute=0, second=0), [0.31, 0.32, 0.33])
    feed = feed_from_state({'prices': raw}, now=NOW)
    payload = json.loads(feed['import_json'])
    assert payload['start_datetime'] == NOW.replace(minute=0, second=0).isoformat()
    assert payload['interval'] == '1:00:00'
    assert payload['elecprice_marketprice_wh'] == [0.00031, 0.00032, 0.00033]
    assert feed['hours'] == 3 and feed['start'] == payload['start_datetime']


def test_a_gap_ends_the_series_where_eos_stops_knowing():
    raw = prices(NOW.replace(minute=0), [0.31, 0.32])
    raw.update(prices(NOW.replace(minute=0) + timedelta(hours=4), [0.34]))
    assert feed_from_state({'prices': raw}, now=NOW)['hours'] == 2


def test_hours_before_now_and_entries_that_are_not_hours_are_left_out():
    start = NOW.replace(minute=0, second=0)
    raw = {**prices(start - timedelta(hours=2), [0.30, 0.30]), **prices(start, [0.31, 0.32])}
    raw[(start + timedelta(hours=2, minutes=30)).isoformat()] = 0.33
    raw[(start + timedelta(hours=2)).isoformat().replace('+01:00', '')] = 0.33
    assert feed_from_state({'prices': raw}, now=NOW)['hours'] == 2


def test_a_broken_price_is_no_price_and_no_import():
    raw = prices(NOW.replace(minute=0), [0.31, 5000.0])
    assert feed_from_state({'prices': raw}, now=NOW) is None


def test_a_chosen_attribute_is_read_and_a_sensor_without_one_gives_nothing():
    raw = prices(NOW.replace(minute=0), [0.31])
    assert feed_from_state({'stunden': raw}, attribute='stunden', now=NOW)['hours'] == 1
    assert feed_from_state({'prices': raw}, attribute='stunden', now=NOW) is None
    assert feed_from_state({}, now=NOW) is None
    assert feed_from_state({'prices': {'heute': 0.31}}, now=NOW) is None


def test_a_nan_price_ends_the_series_like_a_gap():
    raw = prices(NOW.replace(minute=0), [0.31, None, 0.33])
    assert feed_from_state({'prices': raw}, now=NOW)['hours'] == 1
