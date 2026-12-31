"""Drive the heat pump grid lock from the EOS plan (the integration has no heat pump driver).

EOS plans the heat pump hour by hour as ``heat-pump1_planned_electric_w``; when it wants the
heat pump to run this hour the Luxtronik Smart-Grid select goes to its allow option, otherwise
to its lock option — the same hard grid-lock signal Home Assistant's HEMS used. Off until
enabled in the entry options; a plan without the current hour holds the last lock instead of
guessing, so a dead EOS neither freezes the house nor ignores the plan.
"""
from datetime import datetime, timezone
import logging

from ..energy.eos.heat_control import should_heat

_LOGGER = logging.getLogger(__name__)


def plan_data(solution):
    """The per-hour plan dict. The heat pump run hours live in the prediction part; the
    solution part only carries the committed battery operations, so prediction wins."""
    for part in ('prediction', 'solution'):
        data = ((solution or {}).get(part) or {}).get('data')
        if isinstance(data, dict) and data:
            return data
    return {}


class HeatControl:
    def __init__(self, coordinator):
        self.coordinator = coordinator
        self.task = None
        self.last = None

    def config(self):
        """The entry's heat control settings; disabled and unconfigured by default."""
        entry = self.coordinator.entry
        options = {**entry.data, **entry.options}
        rooms = [str(options.get(key) or '').strip()
                 for key in ('heat_min_room_entity', 'heat_min_room_entity_alt')]
        return {'enabled': bool(options.get('heat_control_enabled')),
                'entity': str(options.get('heat_grid_entity') or ''),
                'allow': str(options.get('heat_allow_option') or 'off'),
                'lock': str(options.get('heat_lock_option') or 'plus_minus'),
                'floor': float(options.get('heat_floor_w', 50)),
                'min_room': [room for room in rooms if room],
                'min_room_c': float(options.get('heat_min_room_c', 17)),
                'force_start': str(options.get('heat_force_start') or '').strip(),
                'force_end': str(options.get('heat_force_end') or '').strip()}

    def _below_floor(self, config):
        """True when the coldest configured room sensor is under the comfort floor; a sensor that
        reads unavailable is ignored, so a dead sensor never blocks heating on its own."""
        if not config['min_room'] or config['min_room_c'] <= 0:
            return False
        values = []
        for entity in config['min_room']:
            state = self.coordinator.hass.states.get(entity)
            try:
                values.append(float(state.state))
            except (AttributeError, TypeError, ValueError):
                continue
        return bool(values) and min(values) < config['min_room_c']

    def _local_now(self):
        """Wall-clock now in the plant's own timezone (falls back to system local time)."""
        tz_name = getattr(getattr(self.coordinator.hass, 'config', None), 'time_zone', None)
        if tz_name:
            try:
                from zoneinfo import ZoneInfo
                return datetime.now(ZoneInfo(str(tz_name)))
            except Exception:
                pass
        return datetime.now().astimezone()

    def _in_force_window(self, config, now):
        """True when the wall-clock time is inside the forced heating window (independent of the
        plan); a window that starts after its end wraps past midnight, e.g. 22:00-06:00."""
        start, end = config['force_start'], config['force_end']
        if not start or not end or start == end:
            return False
        try:
            sh, sm = (int(part) for part in start.split(':')[:2])
            eh, em = (int(part) for part in end.split(':')[:2])
        except ValueError:
            return False
        now_min = now.hour * 60 + now.minute
        start_min, end_min = sh * 60 + sm, eh * 60 + em
        if start_min <= end_min:
            return start_min <= now_min < end_min
        return now_min >= start_min or now_min < end_min

    def schedule(self):
        """Read the plan and set the grid lock when the control is on and nothing is running."""
        config = self.config()
        if not config['enabled'] or not config['entity']:
            return
        if self.task is not None and not self.task.done():
            return
        self.task = self.coordinator.hass.async_create_background_task(
            self._apply(config), 'EOS heat control')

    async def _apply(self, config):
        if not config['enabled'] or not config['entity']:
            return
        coordinator = self.coordinator
        eos = coordinator.app.config.eos
        try:
            solution = await coordinator.hass.async_add_executor_job(eos.solution)
        except Exception as error:
            _LOGGER.warning('Heat control could not read the EOS plan: %s', type(error).__name__)
            return
        want = should_heat(plan_data(solution), datetime.now(timezone.utc), config['floor'])
        cold = self._below_floor(config)
        forced = self._in_force_window(config, self._local_now())
        if cold or forced:
            want = True
        if want is None:
            return
        option = config['allow'] if want else config['lock']
        if option == self.last:
            return
        try:
            await coordinator.hass.services.async_call(
                'select', 'select_option', {'entity_id': config['entity'], 'option': option},
                blocking=True)
        except Exception as error:
            _LOGGER.warning('Heat control could not set the grid lock on %s: %s',
                            config['entity'], type(error).__name__)
            return
        self.last = option
        _LOGGER.info('Heat control set the grid lock: run=%s option=%s comfort_floor=%s forced=%s',
                     want, option, cold, forced)
