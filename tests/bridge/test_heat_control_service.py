"""The heat control service turns the EOS plan into the Smart-Grid select."""
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from custom_components.eos_energiezentrale.bridge.heat_control import HeatControl, plan_data


def _hour(offset=0):
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return (now + timedelta(hours=offset)).isoformat()


def _solution(watts):
    return {'solution': {'data': {_hour(): {'heat-pump1_planned_electric_w': watts}}}}


class _States:
    def __init__(self):
        self.rows = {}

    def set(self, entity, state):
        self.rows[entity] = SimpleNamespace(state=state)

    def get(self, entity):
        return self.rows.get(entity)


class _Hass:
    def __init__(self):
        self.calls = []
        self.services = self
        self.states = _States()

    async def async_add_executor_job(self, fn, *args):
        return fn(*args)

    async def async_call(self, domain, service, data, blocking=False):
        self.calls.append((domain, service, data))


class _Coordinator:
    def __init__(self, options, solution):
        self.entry = SimpleNamespace(data={}, options=options)
        self.hass = _Hass()
        self.app = SimpleNamespace(config=SimpleNamespace(
            eos=SimpleNamespace(solution=lambda: solution)))


class HeatControlServiceCase(unittest.IsolatedAsyncioTestCase):
    async def test_plan_wants_the_heat_pump_sets_the_allow_option(self):
        coordinator = _Coordinator({'heat_control_enabled': True, 'heat_grid_entity': 'select.sg'},
                                   _solution(500))
        control = HeatControl(coordinator)
        await control._apply(control.config())
        self.assertEqual(coordinator.hass.calls, [
            ('select', 'select_option', {'entity_id': 'select.sg', 'option': 'off'})])

    async def test_plan_without_heat_sets_the_lock_option(self):
        coordinator = _Coordinator({'heat_control_enabled': True, 'heat_grid_entity': 'select.sg',
                                    'heat_lock_option': 'plus_minus'}, _solution(0))
        control = HeatControl(coordinator)
        await control._apply(control.config())
        self.assertEqual(coordinator.hass.calls[-1][2]['option'], 'plus_minus')

    async def test_a_plan_without_the_current_hour_holds_the_lock(self):
        coordinator = _Coordinator({'heat_control_enabled': True, 'heat_grid_entity': 'select.sg'},
                                   {'solution': {'data': {}}})
        control = HeatControl(coordinator)
        await control._apply(control.config())
        self.assertEqual(coordinator.hass.calls, [])

    async def test_disabled_control_never_touches_the_grid_lock(self):
        coordinator = _Coordinator({'heat_control_enabled': False, 'heat_grid_entity': 'select.sg'},
                                   _solution(500))
        control = HeatControl(coordinator)
        await control._apply(control.config())
        self.assertEqual(coordinator.hass.calls, [])

    async def test_the_same_option_is_not_written_twice(self):
        coordinator = _Coordinator({'heat_control_enabled': True, 'heat_grid_entity': 'select.sg'},
                                   _solution(500))
        control = HeatControl(coordinator)
        await control._apply(control.config())
        await control._apply(control.config())
        self.assertEqual(len(coordinator.hass.calls), 1)

    async def test_a_cold_room_forces_allow_even_when_the_plan_locks(self):
        coordinator = _Coordinator({'heat_control_enabled': True, 'heat_grid_entity': 'select.sg',
                                    'heat_min_room_entity': 'sensor.room', 'heat_min_room_c': 17},
                                   _solution(0))
        coordinator.hass.states.set('sensor.room', '16.4')
        control = HeatControl(coordinator)
        await control._apply(control.config())
        self.assertEqual(coordinator.hass.calls[-1][2]['option'], 'off')

    async def test_a_warm_room_leaves_the_plan_lock_in_place(self):
        coordinator = _Coordinator({'heat_control_enabled': True, 'heat_grid_entity': 'select.sg',
                                    'heat_lock_option': 'plus_minus',
                                    'heat_min_room_entity': 'sensor.room', 'heat_min_room_c': 17},
                                   _solution(0))
        coordinator.hass.states.set('sensor.room', '20.1')
        control = HeatControl(coordinator)
        await control._apply(control.config())
        self.assertEqual(coordinator.hass.calls[-1][2]['option'], 'plus_minus')

    async def test_the_colder_of_two_room_sensors_decides(self):
        coordinator = _Coordinator({'heat_control_enabled': True, 'heat_grid_entity': 'select.sg',
                                    'heat_min_room_entity': 'sensor.a', 'heat_min_room_entity_alt': 'sensor.b',
                                    'heat_min_room_c': 17}, _solution(0))
        coordinator.hass.states.set('sensor.a', '20.0')
        coordinator.hass.states.set('sensor.b', '16.0')
        control = HeatControl(coordinator)
        await control._apply(control.config())
        self.assertEqual(coordinator.hass.calls[-1][2]['option'], 'off')

    async def test_a_dead_room_sensor_is_ignored_and_never_forces_heat(self):
        coordinator = _Coordinator({'heat_control_enabled': True, 'heat_grid_entity': 'select.sg',
                                    'heat_lock_option': 'plus_minus',
                                    'heat_min_room_entity': 'sensor.dead', 'heat_min_room_entity_alt': 'sensor.ok',
                                    'heat_min_room_c': 17}, _solution(0))
        coordinator.hass.states.set('sensor.dead', 'unavailable')
        coordinator.hass.states.set('sensor.ok', '21.0')
        control = HeatControl(coordinator)
        await control._apply(control.config())
        self.assertEqual(coordinator.hass.calls[-1][2]['option'], 'plus_minus')

    async def test_a_cold_room_forces_allow_even_without_a_plan_hour(self):
        coordinator = _Coordinator({'heat_control_enabled': True, 'heat_grid_entity': 'select.sg',
                                    'heat_min_room_entity': 'sensor.room', 'heat_min_room_c': 17},
                                   {'solution': {'data': {}}})
        coordinator.hass.states.set('sensor.room', '15.0')
        control = HeatControl(coordinator)
        await control._apply(control.config())
        self.assertEqual(coordinator.hass.calls[-1][2]['option'], 'off')

    def test_plan_data_prefers_the_prediction_where_the_heat_plan_lives(self):
        self.assertEqual(plan_data({'prediction': {'data': {'y': 2}},
                                    'solution': {'data': {'x': 1}}}), {'y': 2})
        self.assertEqual(plan_data({'solution': {'data': {'x': 1}}}), {'x': 1})
        self.assertEqual(plan_data({}), {})

    def _window(self, start, end):
        return HeatControl(_Coordinator({}, {}))._in_force_window(
            {'force_start': start, 'force_end': end}, datetime(2026, 1, 1, self.h, self.m))

    def test_force_window_inside_outside_and_boundaries(self):
        self.h, self.m = 3, 0
        self.assertTrue(self._window('00:00', '06:00'))          # 03:00 inside
        self.h, self.m = 12, 0
        self.assertFalse(self._window('00:00', '06:00'))         # 12:00 outside
        self.h, self.m = 6, 0
        self.assertFalse(self._window('00:00', '06:00'))         # end is exclusive
        self.h, self.m = 5, 59
        self.assertTrue(self._window('00:00', '06:00'))          # last minute inside

    def test_force_window_wraps_past_midnight(self):
        self.h, self.m = 23, 30
        self.assertTrue(self._window('22:00', '06:00'))          # evening of the window
        self.h, self.m = 2, 0
        self.assertTrue(self._window('22:00', '06:00'))          # morning of the window
        self.h, self.m = 12, 0
        self.assertFalse(self._window('22:00', '06:00'))         # midday outside

    def test_force_window_disabled_when_empty_or_equal(self):
        self.h, self.m = 3, 0
        self.assertFalse(self._window('', ''))
        self.assertFalse(self._window('00:00', '00:00'))

    def test_local_now_accepts_string_timezone(self):
        # hass.config.time_zone is a string name, not a tzinfo — _local_now must handle it.
        from types import SimpleNamespace
        coordinator = _Coordinator({}, _solution(0))
        coordinator.hass.config = SimpleNamespace(time_zone='Europe/Berlin')
        now = HeatControl(coordinator)._local_now()
        self.assertIsNotNone(now.tzinfo)

    async def test_force_window_heats_even_when_the_plan_locks(self):
        coordinator = _Coordinator({'heat_control_enabled': True, 'heat_grid_entity': 'select.sg',
                                    'heat_lock_option': 'plus_minus',
                                    'heat_force_start': '00:00', 'heat_force_end': '06:00'}, _solution(0))
        control = HeatControl(coordinator)
        control._local_now = lambda: datetime(2026, 1, 1, 3, 0)
        await control._apply(control.config())
        self.assertEqual(coordinator.hass.calls[-1][2]['option'], 'off')

    async def test_outside_the_force_window_the_plan_locks_again(self):
        coordinator = _Coordinator({'heat_control_enabled': True, 'heat_grid_entity': 'select.sg',
                                    'heat_lock_option': 'plus_minus',
                                    'heat_force_start': '00:00', 'heat_force_end': '06:00'}, _solution(0))
        control = HeatControl(coordinator)
        control._local_now = lambda: datetime(2026, 1, 1, 12, 0)
        await control._apply(control.config())
        self.assertEqual(coordinator.hass.calls[-1][2]['option'], 'plus_minus')
