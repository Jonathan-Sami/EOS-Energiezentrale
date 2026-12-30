"""The grid lock follows the hour EOS plans the heat pump to run."""
from datetime import datetime, timedelta, timezone

from custom_components.eos_energiezentrale.energy.eos.heat_control import planned_electric_w, should_heat

BERLIN = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 31, 3, 20, tzinfo=BERLIN)


def plan(hours):
    """{hour-offset: watts} as an EOS per-hour dict on the hour in Berlin time."""
    start = NOW.replace(minute=0, second=0, microsecond=0)
    return {(start + timedelta(hours=i)).isoformat(): {'heat-pump1_planned_electric_w': w}
            for i, w in enumerate(hours)}


def test_the_running_hour_is_read_and_the_rest_is_not():
    assert planned_electric_w(plan([214.5, 253.6, 0.0]), NOW) == 214.5


def test_a_running_hour_frees_and_a_zero_hour_locks_the_grid():
    assert should_heat(plan([214.5, 0.0]), NOW) is True
    assert should_heat(plan([0.0, 214.5]), NOW) is False


def test_a_trickle_below_the_floor_is_no_run():
    assert should_heat(plan([30.0]), NOW) is False
    assert should_heat(plan([30.0]), NOW, floor_w=10.0) is True


def test_no_plan_for_the_hour_is_neither_free_nor_lock_but_a_hold():
    assert should_heat({}, NOW) is None
    assert should_heat(plan([0.0, 0.0]), NOW + timedelta(hours=5)) is None
    assert should_heat(None, NOW) is None


def test_a_plan_in_another_zone_is_matched_by_wall_hour():
    utc = NOW.astimezone(timezone.utc)
    data = {utc.isoformat(): {'heat-pump1_planned_electric_w': 300.0}}
    assert planned_electric_w(data, NOW) == 300.0
