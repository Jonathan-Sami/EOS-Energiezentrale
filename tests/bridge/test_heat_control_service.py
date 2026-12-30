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


class _Hass:
    def __init__(self):
        self.calls = []
        self.services = self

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

    def test_plan_data_prefers_the_prediction_where_the_heat_plan_lives(self):
        self.assertEqual(plan_data({'prediction': {'data': {'y': 2}},
                                    'solution': {'data': {'x': 1}}}), {'y': 2})
        self.assertEqual(plan_data({'solution': {'data': {'x': 1}}}), {'x': 1})
        self.assertEqual(plan_data({}), {})
