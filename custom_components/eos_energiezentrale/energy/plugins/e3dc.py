"""E3/DC storage via the RSCP Fernsteuerung (external control) entities.

The E3/DC exposes external control as a switch (``fernsteuerung``) and one signed setpoint
(``leistung``): a positive value charges, a negative value discharges, and switching the
Fernsteuerung off hands the storage back to the E3/DC's own logic (AUTO). Home Assistant's
E3/DC integration silently ignores a setpoint above the storage's maximum charge power, so the
charge and discharge limits are configured here (2250 W on this site) and never read from the
entity's own range, which is far wider.
"""
from ..sdk import (
    BatteryDriver, BatteryFeatures, BatteryReading, PluginField, PluginInfo,
    confirmed_state, entity_reading, number, parameters, plugin_operation, report_time,
)


class E3dcBattery(BatteryDriver):
    info = PluginInfo("e3dc", "E3/DC Fernsteuerung", "battery")
    writes_via_home_assistant = True
    configuration = (
        PluginField("soc", "Ladezustand", domains=("sensor",)),
        PluginField("soc_scale", "SoC-Einheit", "choice", default="percent", choices=("percent", "factor")),
        PluginField("battery_power", "Batterieleistung (vorzeichenbehaftet)", domains=("sensor",)),
        PluginField("battery_power_sign", "Vorzeichen der Leistung", "choice",
                    default="charging_positive", choices=("charging_positive", "discharging_positive")),
        PluginField("fernsteuerung", "Fernsteuerung (Schalter)", domains=("switch",)),
        PluginField("leistung", "Fernsteuerung-Leistung (Sollwert)", domains=("number",)),
        PluginField("max_charge_w", "Maximale Ladeleistung (W)", "number", default=2250),
        PluginField("max_discharge_w", "Maximale Entladeleistung (W)", "number", default=2250),
    )

    def __init__(self, ha, params):
        values = parameters(self.configuration, params)
        self.ha = ha
        self.soc_scale = values["soc_scale"]
        self.sign = -1 if values["battery_power_sign"] == "discharging_positive" else 1
        # The contract names these keys for every battery; the E3/DC has no mode select and reads one
        # signed power, so they stay empty and are never written (empty ids are not bound).
        self.ids = {key: values[key] for key in ("soc", "battery_power", "fernsteuerung", "leistung")}
        self.ids.update(charge_power="", discharge_power="", mode="")
        self.max_charge = int(values["max_charge_w"])
        self.max_discharge = int(values["max_discharge_w"])
        self.features = BatteryFeatures(charge_limit=True, discharge_limit=True,
                                        grid_charge=True, grid_discharge=True)

    def _read(self, states, now):
        self._source_problems = {}
        soc = entity_reading(self, states, now, "soc", "soc", 120, ("battery_soc",),
                             {None, "1"} if self.soc_scale == "factor" else {None, "%"})
        if soc is not None and self.soc_scale == "factor":
            soc *= 100
        power = entity_reading(self, states, now, "battery_power", "power", 120,
                               ("battery_charge", "battery_discharge"))
        sample = report_time(states, self.ids["battery_power"])
        charge = max(0, power * self.sign) if power is not None else None
        discharge = max(0, -power * self.sign) if power is not None else None
        return BatteryReading(soc, charge, discharge, report_time(states, self.ids["soc"]), sample, sample)

    @plugin_operation("power_limits")
    def power_limits(self, states):
        return (self.max_charge, self.max_discharge)

    def setpoint(self, command):
        """The forced Fernsteuerung setpoint: positive charges, negative discharges, 0 stops.

        The E3/DC takes one signed power, so a permission envelope (``limits``) collapses to a
        single direction; charging wins over discharging when both are offered.
        """
        if command.mode == "grid_discharge":
            return -min(command.discharge_w, self.max_discharge)
        if command.mode == "grid_charge":
            return min(command.charge_w, self.max_charge)
        if command.mode == "block_discharge":
            return min(command.charge_w, self.max_charge)
        if command.charge_w > 0:
            return min(command.charge_w, self.max_charge)
        if command.discharge_w > 0:
            return -min(command.discharge_w, self.max_discharge)
        return 0

    @plugin_operation("apply")
    def _apply(self, command, states):
        attrs = self.ha.state(self.ids["leistung"]).get("attributes", {})
        step = number(attrs.get("step")) or 1
        watts = int(round(self.setpoint(command) / step) * step)
        if states.get(self.ids["fernsteuerung"], {}).get("state") != "on":
            self.ha.set(self.ids["fernsteuerung"], True)
            confirmed_state(self.ha, self.ids["fernsteuerung"], lambda row: row.get("state") == "on")
        self.ha.set(self.ids["leistung"], watts)
        confirmed_state(self.ha, self.ids["leistung"],
                        lambda row: number(row.get("state")) is not None
                        and abs(float(row["state"]) - watts) <= step / 2)

    @plugin_operation("release")
    def _release(self, states):
        if states.get(self.ids["fernsteuerung"], {}).get("state") != "off":
            self.ha.set(self.ids["fernsteuerung"], False)
            confirmed_state(self.ha, self.ids["fernsteuerung"], lambda row: row.get("state") == "off")


PLUGINS = (E3dcBattery,)
