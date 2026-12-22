"""Offline test for issue #8: elevator down and up buttons.

The calls were switches up to v1.4.36. They are buttons now: each press is
one call, and a switch that stays "off" after being turned on was confusing.
The unique ids are unchanged.

  1. Center v2 registers one "Elevator down" and one "Elevator up" button,
     with the same unique ids as the old switches.
  2. Down sends "down", up sends "up" (the official app,
     com.mobiletalk.valley 1.5.4, calls /v2/api/elevator/{up|down}).
  3. No floor or direction sensors: they came only from the admin stream,
     which answers 401 even to a 2.0 account, and were removed after v1.4.36.

Loads the real const.py, center.py, device.py, button.py and sensor.py with
stubbed Home Assistant modules. Run with: python3 tests/test_elevator_switches.py
"""

import asyncio
import enum
import importlib.util
import os
import sys
import types

REPO = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "custom_components",
    "bestin",
)


class _Platform(enum.Enum):
    BINARY_SENSOR = "binary_sensor"
    CLIMATE = "climate"
    COVER = "cover"
    FAN = "fan"
    LIGHT = "light"
    SENSOR = "sensor"
    SWITCH = "switch"
    TEXT = "text"
    TIME = "time"
    BUTTON = "button"
    EVENT = "event"
    LOCK = "lock"
    ALARM_CONTROL_PANEL = "alarm_control_panel"
    NUMBER = "number"
    SELECT = "select"


class _Placeholder(str):
    """A name from a stubbed module; its attributes are placeholders too."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _Placeholder(f"{self}.{name}")

    def __call__(self, *args, **kwargs):
        return _Placeholder(self)


class _Stub(types.ModuleType):
    """Any name not set explicitly is a placeholder."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _Placeholder(name)


def _module(name, **attrs):
    mod = _Stub(name)
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


class _Entity:
    @property
    def available(self):
        return True


class _DeviceInfo(dict):
    __annotations__ = {}


for name in (
    "aiohttp",
    "xmltodict",
    "homeassistant",
    "homeassistant.components",
    "homeassistant.components.climate",
    "homeassistant.components.climate.const",
    "homeassistant.components.fan",
    "homeassistant.components.light",
    "homeassistant.config_entries",
    "homeassistant.helpers",
    "homeassistant.helpers.dispatcher",
    "homeassistant.helpers.entity_platform",
    "homeassistant.helpers.event",
):
    _module(name)
_module(
    "homeassistant.const",
    Platform=_Platform,
    STATE_ON="on",
    STATE_OFF="off",
    ATTR_STATE="state",
    WIND_SPEED="wind_speed",
)
_module("homeassistant.core", callback=lambda f: f, HomeAssistant=object)
_module("homeassistant.exceptions", HomeAssistantError=Exception)
_module("homeassistant.helpers.entity", Entity=_Entity)
_module("homeassistant.helpers.device_registry", DeviceInfo=_DeviceInfo)
_module("homeassistant.components.sensor", SensorEntity=_Entity, DOMAIN="sensor")
_module("homeassistant.components.switch", SwitchEntity=_Entity, DOMAIN="switch")
_module("homeassistant.components.button", ButtonEntity=_Entity, DOMAIN="button")

pkg = types.ModuleType("bst")
pkg.__path__ = [REPO]
sys.modules["bst"] = pkg
_module("bst.hub", BestinHub=object)


def _load(name):
    spec = importlib.util.spec_from_file_location(f"bst.{name}", f"{REPO}/{name}.py")
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = "bst"
    sys.modules[f"bst.{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


const = _load("const")
_load("until")
center = _load("center")
_load("device")
switch = _load("switch")
button = _load("button")
sensor = _load("sensor")

failures = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        failures.append(name)


# --- registration, as _v2_device_status does it ------------------------------
# The real constructor, so a new attribute in __init__ can't break this test.
api = center.BestinCenterAPI(
    types.SimpleNamespace(), types.SimpleNamespace(data={}, options={}), {}, "hub",
    const.SMART_HOME_2, lambda signal, device: None,
)
api.site_categories = {"elevator"}
api._register_elevator_buttons()

switches = {k: v for k, v in api.devices.items() if v.domain == "button"}
check("switch ids", sorted(switches),
      ["bestin_elevator_1_1", "bestin_elevator_1_up"])
check("no floor or direction sensors", sorted(api.devices), sorted(switches))
check("down switch unique id unchanged", switches["bestin_elevator_1_1"].unique_id,
      "bestin_elevator_1_1")
check("up switch unique id", switches["bestin_elevator_1_up"].unique_id,
      "bestin_elevator_1_up")
check("up switch type", switches["bestin_elevator_1_up"].info.device_type, "elevator:up")

# --- each switch sends its direction ------------------------------------------
sent = []


async def fake_call(direction="down"):
    sent.append(direction)


api.elevator_call_request = fake_call
for dev_id in sorted(switches):
    asyncio.run(api.enqueue_command(dev_id, None, switch="on"))
check("switch directions", sent, ["down", "up"])

# --- names and icons -----------------------------------------------------------
hub = types.SimpleNamespace(
    api=api,
    available=True,
    entity_groups={"switch": set(), "sensor": set(), "button": set()},
    hub_id="hub",
)
for dev_id, name, icon in (
    ("bestin_elevator_1_1", "Elevator down", "mdi:elevator-down"),
    ("bestin_elevator_1_up", "Elevator up", "mdi:elevator-up"),
):
    entity = button.BestinButton(switches[dev_id], hub)
    check(f"{dev_id} name", entity._attr_name, name)
    check(f"{dev_id} icon", entity._attr_icon, icon)

# --- pressing a button makes one call -----------------------------------------
sent.clear()
asyncio.run(button.BestinButton(switches["bestin_elevator_1_up"], hub).async_press())
check("pressing Elevator up calls up once", sent, ["up"])

# --- registration follows the site, or an old setup's wallpad IP -------------
for label, ip, cats, want in (
    ("site without elevator", None, set(), []),
    ("site not read yet", None, None, []),
    ("old setup with a wallpad IP", "10.0.0.2", set(), ["bestin_elevator_1_1", "bestin_elevator_1_up"]),
):
    api.devices = {}
    api.register_elevator = ip
    api.site_categories = cats
    api._register_elevator_buttons()
    check(label, sorted(api.devices), want)

print()
print("FAILURES:", failures if failures else "none")
sys.exit(1 if failures else 0)
