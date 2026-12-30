"""The user's own price sensor as the price source of EOS (tariff kind 'sensor').

EOS gets the provider ElecPriceImport; this service keeps its import current. Every
coordinator cycle it reads the sensor, and a changed series goes to EOS followed by one
plan run, so the plan is planned with the newest prices. A missing or unusable sensor is
reported as a notice; the last written series then stays in EOS.
"""
from functools import partial
import logging
from time import monotonic

from ..energy.eos.price_import import feed_from_state
from ..energy.sdk.http import request
from ..energy.sdk.planning import external_planning
from .configuration import GUIDED_TARIFF

_LOGGER = logging.getLogger(__name__)
# Seconds between two looks at the sensor when nothing changed; the coordinator cycle is the driver.
LOOK_INTERVAL_S = 300


class PriceFeed:
    def __init__(self, coordinator):
        self.coordinator = coordinator
        self.written = None
        self.task = None
        self.next_look = 0.0

    def tariff(self):
        """The tariff answers of the entry, empty when the setup never stored them."""
        entry = self.coordinator.entry
        return (({**entry.data, **entry.options}.get(GUIDED_TARIFF) or {}).get('tariff') or {})

    def schedule(self):
        """Look at the sensor when its prices drive EOS and the last look is old enough."""
        if self.task is not None and not self.task.done():
            return
        tariff = self.tariff()
        if tariff.get('kind') != 'sensor':
            return
        if monotonic() < self.next_look:
            return
        self.next_look = monotonic() + LOOK_INTERVAL_S
        entity = str(tariff.get('entity') or '')
        state = self.coordinator.hass.states.get(entity) if entity else None
        attributes = dict(state.attributes) if state is not None else {}
        feed = feed_from_state(attributes, tariff.get('attribute'))
        if feed is None:
            self.coordinator.report_notice('price_feed', 'price_sensor_unusable',
                                           {'entity': entity or None})
            _LOGGER.warning('Price sensor gives no usable hourly prices: entity=%s', entity or '-')
            return
        self.coordinator.report_success('price_feed')
        if feed['import_json'] != self.written:
            self.task = self.coordinator.hass.async_create_background_task(
                self._feed(feed), 'EOS price feed')

    async def _feed(self, feed):
        coordinator = self.coordinator
        eos = coordinator.app.config.eos
        try:
            changed = await coordinator.hass.async_add_executor_job(eos.set_price_import, feed['import_json'])
            if changed and not external_planning(coordinator.app.config.options):
                # One plan with the new prices; the plan polling picks the result up.
                await coordinator.hass.async_add_executor_job(
                    partial(request, eos.url + '/v1/energy-management/run', method='POST', payload={}))
        except Exception as error:
            coordinator.report_notice('price_feed', 'price_feed_failed',
                                      {'reason': getattr(error, 'reason', None) or type(error).__name__})
            _LOGGER.warning('Price feed to EOS failed: reason=%s',
                            getattr(error, 'reason', None) or type(error).__name__)
            return
        if changed:
            self.written = feed['import_json']
            _LOGGER.info('Price feed updated the EOS import: hours=%d start=%s', feed['hours'], feed['start'])
