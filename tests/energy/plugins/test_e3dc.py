"""The E3/DC Fernsteuerung driver maps a command to one signed setpoint and hands back on release."""
import pytest

from custom_components.eos_energiezentrale.energy.control.drivers import BATTERY_DRIVERS
from custom_components.eos_energiezentrale.energy.sdk import BatteryCommand
from helpers.common import NOW
from helpers.plugins import EntityHA, row


PARAMS = {'soc': 'sensor.soc', 'battery_power': 'sensor.bp', 'fernsteuerung': 'switch.f',
          'leistung': 'number.l', 'max_charge_w': 2250, 'max_discharge_w': 2250}


@pytest.fixture
def e3dc():
    rows = {'sensor.soc': row(50, '%'), 'sensor.bp': row(0, 'W'),
            'switch.f': row('off'), 'number.l': row(0, 'W', min=-10000, max=10000, step=50)}
    ha = EntityHA(rows)
    return BATTERY_DRIVERS['e3dc'](ha, PARAMS), ha, rows


def setpoint(driver, mode, charge_w=0, discharge_w=0):
    return driver.setpoint(BatteryCommand(mode, charge_w, discharge_w))


def test_grid_charge_and_discharge_are_clamped_to_the_configured_limits(e3dc):
    driver, _, _ = e3dc
    assert setpoint(driver, 'grid_charge', 3000) == 2250
    assert setpoint(driver, 'grid_discharge', 0, 3000) == -2250


def test_a_limits_envelope_collapses_to_one_signed_direction(e3dc):
    driver, _, _ = e3dc
    assert setpoint(driver, 'limits', 0, 1500) == -1500
    assert setpoint(driver, 'limits', 1200, 0) == 1200
    assert setpoint(driver, 'limits', 0, 0) == 0
    assert setpoint(driver, 'block_discharge', 800, 0) == 800


def test_apply_switches_the_fernsteuerung_on_and_writes_the_signed_setpoint(e3dc):
    driver, ha, rows = e3dc
    driver.apply(BatteryCommand('grid_charge', 2000, 0), rows)
    assert rows['switch.f']['state'] == 'on'
    assert ('number.l', 2000) in ha.commands


def test_a_discharge_command_writes_a_negative_setpoint(e3dc):
    driver, ha, rows = e3dc
    driver.apply(BatteryCommand('grid_discharge', 0, 1500), rows)
    assert ('number.l', -1500) in ha.commands


def test_the_setpoint_is_rounded_to_the_entity_step(e3dc):
    driver, ha, rows = e3dc
    driver.apply(BatteryCommand('grid_charge', 1230, 0), rows)
    assert ('number.l', 1250) in ha.commands


def test_release_hands_the_storage_back_to_the_e3_dc(e3dc):
    driver, ha, rows = e3dc
    driver.apply(BatteryCommand('grid_charge', 2000, 0), rows)
    driver.release(rows)
    assert rows['switch.f']['state'] == 'off'


def test_read_splits_the_signed_power_into_charge_and_discharge(e3dc):
    driver, _, rows = e3dc
    rows['sensor.bp']['state'] = '1500'
    reading = driver.read(rows, NOW)
    assert (reading.soc, reading.charge, reading.discharge) == (50, 1500, 0)
    rows['sensor.bp']['state'] = '-1500'
    reading = driver.read(rows, NOW)
    assert (reading.charge, reading.discharge) == (0, 1500)
