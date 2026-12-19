"""Offline tests for the v1.4.16 per-room temperature sensor option.

Through the iPark web app the wallpad's temperature arrives as whole degrees,
rounded down (the wall unit itself shows halves), and the wall unit reads high. A mapped HA
sensor drives the duty cycle instead, but ON pulses must still be computed
from the wallpad's own reading because the wallpad compares the setpoint to
its own sensor.
"""

import asyncio
import importlib.util
import logging
import os
import sys
import types

REPO = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "custom_components",
    "bestin",
)

pkg = types.ModuleType("bst")
pkg.__path__ = [REPO]
sys.modules["bst"] = pkg
const = types.ModuleType("bst.const")
const.LOGGER = logging.getLogger("test")
sys.modules["bst.const"] = const

spec = importlib.util.spec_from_file_location("bst.duty_cycle", f"{REPO}/duty_cycle.py")
dc = importlib.util.module_from_spec(spec)
sys.modules["bst.duty_cycle"] = dc
spec.loader.exec_module(dc)

failures = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        failures.append(name)


def make():
    sent = []

    async def _send(room, ctrl):
        sent.append((room, ctrl))

    return dc.DutyCycleController(send_command=_send), sent


# --- control temperature ----------------------------------------------------
st = dc.RoomDutyCycleState(room=1)
check("no readings -> no control temp", st.control_temp, None)
st.current_temp = 27.0
check("wallpad only -> wallpad", st.control_temp, 27.0)
st.sensor_temp = 24.9
check("sensor wins over wallpad", st.control_temp, 24.9)
st.sensor_temp = None
check("sensor gone -> back to wallpad", st.control_temp, 27.0)

# --- no "on/5" before the first poll ----------------------------------------
c, sent = make()
c.set_preset(1, "duty_cycle")               # 22 °C
c.set_sensor_temp(1, 19.0)               # cold room, but no wallpad reading yet
asyncio.run(c._tick())
check("no pulse before the wallpad has reported", sent, [])

# --- sensor decides; the pulse carries the wall setpoint ---------------------
c.upsert_current_temp(1, 25.0)           # wallpad reads high
c.wall_report(1, False, 27.0)            # its setpoint sits above that
asyncio.run(c._tick())
check("cold sensor turns the room on, carrying the wall setpoint",
      sent, [(1, "on/27")])
check("  ...full duty from the sensor error", c.rooms[1].target_duty_pct, 100.0)

# Wallpad alone (25) would be above the 22 setpoint and never heat.
c2, sent2 = make()
c2.set_preset(1, "duty_cycle")
c2.upsert_current_temp(1, 25.0)
c2.wall_report(1, False, 27.0)
asyncio.run(c2._tick())
check("same room without a sensor stays off", sent2, [(1, "off/27")])

# Decimal sensor gives a proportional duty the whole-degree wallpad can't.
c3, _ = make()
c3.set_preset(1, "duty_cycle")              # band 2.0
c3.upsert_current_temp(1, 25.0)
c3.set_sensor_temp(1, 21.3)
duty = c3._compute_duty(c3.rooms[1], dc.PRESET_PROFILES["duty_cycle"])
check("decimal sensor -> fine-grained duty", round(duty, 1), 35.0)


# --- iparkapp: sensor state parsing -----------------------------------------
class _Permissive:
    def __getattr__(self, name):
        return _Permissive()

    def __call__(self, *a, **kw):
        return _Permissive()

    def __iter__(self):
        return iter(())


def _fake(name):
    mod = types.ModuleType(name)
    mod.__getattr__ = lambda attr: _Permissive()
    sys.modules[name] = mod
    return mod


for _name in (
    "aiohttp",
    "homeassistant",
    "homeassistant.components",
    "homeassistant.components.climate",
    "homeassistant.components.climate.const",
    "homeassistant.components.fan",
    "homeassistant.config_entries",
    "homeassistant.const",
    "homeassistant.core",
    "homeassistant.helpers",
    "homeassistant.helpers.event",
):
    _fake(_name)
sys.modules["homeassistant.const"].ATTR_UNIT_OF_MEASUREMENT = "unit_of_measurement"
sys.modules["homeassistant.const"].UnitOfTemperature = types.SimpleNamespace(
    FAHRENHEIT="°F", CELSIUS="°C"
)
sys.modules["homeassistant.core"].callback = lambda func: func
_cc = sys.modules["homeassistant.components.climate.const"]
_cc.ATTR_HVAC_MODE = "hvac_mode"
_cc.HVACMode = types.SimpleNamespace(OFF="off", HEAT="heat")
_cc.SERVICE_SET_TEMPERATURE = "set_temperature"
for _name in ("bst.notify", "bst.errors"):
    _fake(_name)
const.__getattr__ = lambda attr: _Permissive()   # rest of bst.const

_spec = importlib.util.spec_from_file_location(
    "bst.iparkapp_const", f"{REPO}/iparkapp_const.py"
)
ipc = importlib.util.module_from_spec(_spec)
sys.modules["bst.iparkapp_const"] = ipc
_spec.loader.exec_module(ipc)

spec = importlib.util.spec_from_file_location("bst.iparkapp", f"{REPO}/iparkapp.py")
ip = importlib.util.module_from_spec(spec)
sys.modules["bst.iparkapp"] = ip
spec.loader.exec_module(ip)


def S(state, unit="°C"):
    return types.SimpleNamespace(state=state, attributes={"unit_of_measurement": unit})


check("option key", ipc.room_temp_sensor_key(3), "room_temp_sensor_3")
check("celsius passes through", ip.room_sensor_celsius(S("24.9")), 24.9)
check("fahrenheit converted", ip.room_sensor_celsius(S("77", "°F")), 25.0)
check("unavailable -> None", ip.room_sensor_celsius(S("unavailable")), None)
check("unknown -> None", ip.room_sensor_celsius(S("unknown")), None)
check("missing entity -> None", ip.room_sensor_celsius(None), None)


# OFF ends a duty-cycle preset; before, the next tick turned the room back on.
class _Api:
    duty_cycle = None

    def __init__(self):
        self.sent, self.optimistic = [], []

    def _wake_thermostat_poll(self, room):
        pass

    def _snapshot_state(self, uid):
        return None

    def _check_accepted(self, *a):
        pass

    def _optimistic_temper_state(self, room, **fields):
        self.optimistic.append(fields)

    async def send_temper_raw_command(self, room, ctrl):
        self.sent.append(ctrl)
        return True


async def off_pauses_preset():
    api = _Api()
    api.duty_cycle, _ = make()
    api.duty_cycle.set_preset(2, "duty_cycle")
    api.duty_cycle.wall_report(2, False, 26.0)
    check("duty cycle drives room 2", api.duty_cycle.is_active_for(2), True)
    await ip.BestinIparkAppAPI.enqueue_command(api, "bestin_temper_2", None, room="off/22")
    check("OFF carries the wall setpoint, not the target", api.sent, ["off/26"])
    check("OFF pauses the preset",
          (api.duty_cycle.is_active_for(2), api.duty_cycle.has_preset(2)), (False, True))
    api.sent.clear()
    await ip.BestinIparkAppAPI.enqueue_command(api, "bestin_temper_2", None, room="on/21")
    check("ON resumes it, nothing passed through",
          (api.sent, api.duty_cycle.is_active_for(2), api.duty_cycle.get_room(2).user_setpoint),
          ([], True, 21.0))
    # OFF with no preset leaves the preset alone.
    api.optimistic.clear()
    await ip.BestinIparkAppAPI.enqueue_command(api, "bestin_temper_3", None, room="off/20")
    check("plain OFF keeps preset untouched", "preset_mode" in api.optimistic[-1], False)


asyncio.run(off_pauses_preset())


async def plain_heat_goes_to_wallpad():
    api = _Api()
    api.duty_cycle, _ = make()
    await ip.BestinIparkAppAPI.enqueue_command(api, "bestin_temper_2", None, room="on/22")
    check("no preset: heat goes to the wallpad", api.sent, ["on/22"])
    check("  ...the controller leaves it alone", api.duty_cycle.is_active_for(2), False)


asyncio.run(plain_heat_goes_to_wallpad())


# A pulse shows on the entity at once, not at the next poll; going back to
# 'none' drops the duty keys.
class _Dev:
    def __init__(self, state):
        self.info = types.SimpleNamespace(state=state)
        self.pushed = 0

    def update_callbacks(self):
        self.pushed += 1


api = _Api()
api.devices = {f"{ip.BRAND_PREFIX}_temper_1": _Dev({"hvac_mode": "off", "set_temperature": 26.0})}
api.duty_cycle, _ = make()
api.duty_cycle.set_preset(1, "duty_cycle")
api.duty_cycle.upsert_current_temp(1, 21.0)
st = api.duty_cycle.rooms[1]
st.last_sent_phase = True
ip.BestinIparkAppAPI._duty_cycle_changed(api, 1, st)
dev = api.devices[f"{ip.BRAND_PREFIX}_temper_1"]
check("pulse phase pushed", dev.info.state.get("duty_cycle_phase"), "on")
check("  ...with the user's setpoint", dev.info.state.get("set_temperature"), 22.0)
check("  ...and the entity refreshed", dev.pushed > 0, True)
api.duty_cycle.set_preset(1, "none")
ip.BestinIparkAppAPI._duty_cycle_changed(api, 1, api.duty_cycle.rooms[1])
check("'none' drops the duty keys",
      [k for k in dev.info.state if k.startswith("duty_cycle_")], [])
check("  ...and shows preset none", dev.info.state.get("preset_mode"), "none")


# The device page switches a room's thermometer at once, without a reload.
class _Switch(_Api):
    set_room_sensor = ip.BestinIparkAppAPI.set_room_sensor
    _follow_room_sensor = ip.BestinIparkAppAPI._follow_room_sensor
    _apply_room_sensor = ip.BestinIparkAppAPI._apply_room_sensor
    _room_temperature = ip.BestinIparkAppAPI._room_temperature
    room_settings = ip.BestinIparkAppAPI.room_settings
    _room_sensor_changed = ip.BestinIparkAppAPI._room_sensor_changed


ip.ATTR_CURRENT_TEMPERATURE = "current_temperature"
followed, dropped = [], []
ip.async_track_state_change_event = lambda hass, ids, action: followed.append(
    ids) or (lambda: dropped.append(ids))
sw = _Switch()
sw.duty_cycle, _ = make()
sw.room_sensors, sw._room_sensor_unsub = {}, {}
states = {"sensor.lr": S("20.5"), "sensor.lr2": S("21.0")}
sw.hass = types.SimpleNamespace(states=types.SimpleNamespace(get=states.get))
dev = _Dev({"current_temperature": 22.0, "hvac_mode": "heat"})
sw.devices = {f"{ip.BRAND_PREFIX}_temper_1": dev}
check("every iPark room has both settings", sw.room_settings(), (True, True))
sw.set_room_sensor(1, "sensor.lr")
check("picking a sensor follows it", followed, [["sensor.lr"]])
check("  ...and drives the duty cycle", sw.duty_cycle.rooms[1].sensor_temp, 20.5)
check("  ...and shows at once", sw.optimistic[-1], {"current_temperature": 20.5})
sw.set_room_sensor(1, "sensor.lr2")
check("switching drops the old sensor", dropped, [["sensor.lr"]])
check("  ...and uses the new one", sw.duty_cycle.rooms[1].sensor_temp, 21.0)
dev.info.state = {"current_temperature": 21.0, "wallpad_temperature": 23.0,
                  "temperature_sensor": "sensor.lr2"}
sw.set_room_sensor(1, None)
check("picking the wallpad stops following", dropped, [["sensor.lr"], ["sensor.lr2"]])
check("  ...the duty cycle uses the wallpad", sw.duty_cycle.rooms[1].sensor_temp, None)
check("  ...and the card shows the wallpad", dev.info.state, {"current_temperature": 23.0})
check("  ...refreshed", dev.pushed > 0, True)
dev.info.state = {"current_temperature": 23.0, "hvac_mode": "off"}
sw.set_room_sensor(1, "sensor.lr")
check("picking a sensor keeps the wallpad reading",
      (dev.info.state["wallpad_temperature"], dev.info.state["temperature_sensor"]),
      (23.0, "sensor.lr"))
dev.info.state["current_temperature"] = 20.5   # the sensor now shows
sw.set_room_sensor(1, None)
check("  ...so going straight back shows the wallpad again",
      dev.info.state, {"current_temperature": 23.0, "hvac_mode": "off"})

print()
print("FAILURES:", failures if failures else "none")
sys.exit(1 if failures else 0)
