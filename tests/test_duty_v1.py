"""Offline tests for the duty cycle on Smart Home 1.0 (center.py).

1.0 rooms are "temper" devices read and set through the wallpad's web app.
They now duty cycle like per-room 2.0 thermostats, while a 2.0 home without
per-room thermostats keeps the old presets.

Home Assistant is stubbed; center.py needs aiohttp. Run with:
uv run --with aiohttp python tests/test_duty_v1.py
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


class _Permissive:
    def __getattr__(self, name):
        return _Permissive()

    def __call__(self, *a, **kw):
        return _Permissive()

    def __iter__(self):
        return iter(())


def _fake(name, **attrs):
    mod = types.ModuleType(name)
    mod.__getattr__ = lambda attr: _Permissive()
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


for _name in (
    "xmltodict",
    "homeassistant",
    "homeassistant.components",
    "homeassistant.components.climate",
    "homeassistant.components.light",
    "homeassistant.config_entries",
    "homeassistant.helpers",
    "homeassistant.helpers.event",
):
    _fake(_name)
_fake(
    "homeassistant.components.climate.const",
    SERVICE_SET_TEMPERATURE="set_temperature",
    ATTR_HVAC_MODE="hvac_mode",
    ATTR_CURRENT_TEMPERATURE="current_temperature",
    HVACMode=types.SimpleNamespace(HEAT="heat", OFF="off"),
)
_fake("homeassistant.const")
for _key in ("CONF_IP_ADDRESS", "CONF_USERNAME", "CONF_PASSWORD", "CONF_UUID",
             "CONF_SCAN_INTERVAL", "CONF_URL"):
    setattr(sys.modules["homeassistant.const"], _key, _key.lower().removeprefix("conf_"))
_fake("homeassistant.core", callback=lambda func: func)
_fake("homeassistant.util")
_fake("homeassistant.util.dt")

pkg = types.ModuleType("bst")
pkg.__path__ = [REPO]
sys.modules["bst"] = pkg
for _name in ("bst.controller", "bst.until"):
    _fake(_name)
_fake(
    "bst.const",
    LOGGER=logging.getLogger("test"),
    CONF_SESSION="session",
    BRAND_PREFIX="bestin",
    SMART_HOME_1="Smart Home 1.0",
    V2_USER_AGENT="test",
    DOMAIN="bestin",
)


def _load(modname, filename):
    spec = importlib.util.spec_from_file_location(modname, f"{REPO}/{filename}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[modname] = mod
    spec.loader.exec_module(mod)
    return mod


duty_cycle = _load("bst.duty_cycle", "duty_cycle.py")
center = _load("bst.center", "center.py")

failures = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got {got!r}, want {want!r}")
    if not ok:
        failures.append(name)


def make(version, division=0):
    api = object.__new__(center.BestinCenterAPI)
    api.version = version
    api.thermostat_division = division
    api.thermostat_ignored = set()
    api.room_sensors = {}
    api._seeded_rooms = set()
    api.devices = {}
    api.hass = None
    api.sent = []
    api.reads = []
    api.states = {}

    async def request_home_device(device_type, room_id, unit, value, pulse=False):
        api.sent.append((device_type, room_id, unit, value, pulse))

    async def fetch_device_status(device_type, device_number=1):
        api.reads.append((device_type, device_number))

    def set_device(device_type, unit, sub, state):
        api.states[(device_type, str(unit))] = state
        api.devices[f"bestin_{device_type}_{unit}"] = types.SimpleNamespace(
            info=types.SimpleNamespace(state=state)
        )

    api.request_home_device = request_home_device
    api.fetch_device_status = fetch_device_status
    api.set_device = set_device
    api.duty_cycle = duty_cycle.DutyCycleController(
        send_command=api._send_duty_pulse,
        on_state_change=api._duty_cycle_changed,
        refresh=api._read_room_now,
    )
    return api


V1 = "Smart Home 1.0"
api = make(V1)
check("1.0 duty cycles", api.duty_capable, True)
check("1.0 room settings on", api.room_settings(), (True, True))
check("1.0 rooms are temper", api._room_type, "temper")

api._parse_temper_status(1, "1", "on/22/21.0")
st = api.states[("temper", "1")]
check("1.0 temper offers the duty-cycle presets", "duty_cycle" in st["preset_modes"], True)
check("no preset yet", st["preset_mode"], "none")

asyncio.run(api.enqueue_command("bestin_temper_1", None, preset_mode="duty_cycle"))
check("preset picked on 1.0", api.duty_cycle.has_preset(1), True)
check("picking duty_cycle sends nothing by itself", api.sent, [])

asyncio.run(api._send_duty_pulse(1, "on/22.3"))
check("pulse goes to the 1.0 web app, rounded to 0.5",
      api.sent, [("temper", 1, "room1", "on/22.5", True)])
api.sent.clear()

asyncio.run(api._read_room_now(1))
check("reading a room reads its temper", api.reads, [("temper", 1)])
api.reads.clear()

asyncio.run(api.read_duty_rooms())
check("rooms on a preset are read on the 5-minute tick", api.reads, [("temper", 1)])

asyncio.run(api.enqueue_command("bestin_temper_1", None, room="off/22"))
check("off from HA pauses the preset", api.duty_cycle.rooms[1].paused, True)
check("off from HA is sent as usual", api.sent, [("temper", 1, "room1", "off/22", False)])
api.sent.clear()

asyncio.run(api.enqueue_command("bestin_temper_1", None, preset_mode="none"))
check("'none' turns on at its temperature through the web app",
      api.sent[-1][:4], ("temper", 1, "room1", "on/22"))
check("restore on 1.0", api.restore_duty_cycle_state(2, "eco", 20.0, True), True)

# 2.0 without per-room thermostats keeps the old presets.
v2 = make("Smart Home 2.0")
check("2.0 without division does not duty cycle", v2.duty_capable, False)
check("2.0 without division has no room settings", v2.room_settings(), (False, False))
v2._parse_thermostat_status(1, "1", "on/22/21.0")
check("2.0 without division keeps the old presets",
      "duty_cycle" in v2.states[("thermostat", "1")]["preset_modes"], False)
check("2.0 without division: no restore", v2.restore_duty_cycle_state(1, "eco"), False)
# a temper row on a 2.0 home does not duty cycle
v2._parse_temper_status(1, "1", "on/22/21.0")
check("a 2.0 temper row keeps the old presets",
      "duty_cycle" in v2.states[("temper", "1")]["preset_modes"], False)

v2d = make("Smart Home 2.0", division=4)
check("2.0 with division duty cycles", v2d.duty_capable, True)
check("2.0 rooms are thermostat", v2d._room_type, "thermostat")

print()
if failures:
    print(f"{len(failures)} failure(s): {failures}")
    sys.exit(1)
print("all ok")
