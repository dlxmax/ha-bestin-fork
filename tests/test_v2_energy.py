"""Offline test: 2.0 energy usage sensors.

The 2.0 server's energy screen (GET /v2/api/meter/monthly/energies) gives
this month's usage (ENERGY_USE01..) and the same-size average (PYE_AVG01..,
the app's 동일평균) for electricity; the rest use the complex ALL_AVG01..,
since the same-size figure comes as whole numbers
per kind, in the app's order: 01 electricity, 02 water, 03 gas, 04 hot
water, 05 heating. refs/site "site_energy" says how many the complex has.
The sensors reuse the iPark app route's names and sub_ids.

Run with: uv run --with aiohttp python tests/test_v2_energy.py
"""

import asyncio
import datetime
import enum
import importlib.util
import logging
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.join(ROOT, "custom_components", "bestin")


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


for name in (
    "aiohttp",
    "homeassistant",
    "homeassistant.components",
    "homeassistant.components.climate",
    "homeassistant.components.climate.const",
    "homeassistant.components.fan",
    "homeassistant.components.light",
    "homeassistant.config_entries",
    "homeassistant.exceptions",
    "homeassistant.helpers",
    "homeassistant.helpers.aiohttp_client",
    "homeassistant.helpers.device_registry",
    "homeassistant.helpers.dispatcher",
    "homeassistant.helpers.event",
    "homeassistant.helpers.storage",
    "homeassistant.util",
    "homeassistant.util.dt",
    "serial_asyncio_fast",
    "xmltodict",
):
    _module(name)
_module(
    "homeassistant.const",
    Platform=_Platform,
    ATTR_STATE="state",
    WIND_SPEED="wind_speed",
    CONF_PORT="port",
    CONF_USERNAME="username",
    EVENT_HOMEASSISTANT_STOP="stop",
)
_module("homeassistant.core", callback=lambda f: f, HomeAssistant=object, Event=object)


class _Registry:
    """The parts of the entity registry the cleanup uses."""

    def __init__(self, rows):
        self.entities = {
            entity_id: types.SimpleNamespace(
                config_entry_id=entry_id,
                domain=entity_id.split(".")[0],
                unique_id=unique_id,
            )
            for entity_id, entry_id, unique_id in rows
        }

    def async_remove(self, entity_id):
        del self.entities[entity_id]


_registry = _Registry([])
_er = _module("homeassistant.helpers.entity_registry", async_get=lambda hass: _registry)
sys.modules["homeassistant.helpers"].entity_registry = _er
sys.modules["homeassistant.helpers"].device_registry = sys.modules[
    "homeassistant.helpers.device_registry"
]

pkg = types.ModuleType("bst")
pkg.__path__ = [REPO]
sys.modules["bst"] = pkg
_module("bst.hub", BestinHub=object)
_module("bst.notify")


def _load(name, alias=None):
    alias = alias or f"bst.{name}"
    spec = importlib.util.spec_from_file_location(alias, f"{REPO}/{name}.py")
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = "bst"
    sys.modules[alias] = mod
    spec.loader.exec_module(mod)
    return mod


const = _load("const")
_load("iparkapp_const")
_load("errors")
_load("until")
_load("duty_cycle")
controller = _load("controller")
center = _load("center")
iparkapp = _load("iparkapp")
integration = _load("__init__", "bst.integration")

failures = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        failures.append(name)




ROW = {
    "ENERGY_YEAR": "2026", "ENERGY_MONTH": "12",
    "ENERGY_USE01": 86.2, "ENERGY_USE02": 2.6, "ENERGY_USE03": 0.7,
    "ENERGY_USE04": 1.4, "ENERGY_USE05": 0.14, "ENERGY_USE06": 0,
    "ALL_AVG01": 126.377, "ALL_AVG02": 3.942, "ALL_AVG03": 0.737,
    "ALL_AVG04": 4.236, "ALL_AVG05": 0.161, "ALL_AVG06": 0,
    "PYE_AVG01": 115, "PYE_AVG02": 3, "PYE_AVG03": 0,
    "PYE_AVG04": 2, "PYE_AVG05": 0, "PYE_AVG06": 0,
}


class _Resp:
    def __init__(self, status, payload):
        self.status, self.payload = status, payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def raise_for_status(self):
        if self.status >= 400:
            raise RuntimeError(f"HTTP {self.status}")

    async def json(self, content_type=None):
        return self.payload


DAILY = [
    {"ENERGY_YEAR": "2026", "ENERGY_MONTH": "12", "ENERGY_DAY": "13", "ENERGY_USE01": 6.6},
    {"ENERGY_YEAR": "2026", "ENERGY_MONTH": "12", "ENERGY_DAY": "12", "ENERGY_USE01": 9.3},
]


class _Session:
    def __init__(self):
        self.reply = (200, [ROW])
        self.daily = (200, DAILY)
        self.urls = []

    def get(self, url, headers=None):
        self.urls.append(url)
        return _Resp(*(self.daily if "/daily/" in url else self.reply))


class _Now:
    year, month = 2026, 12


center.datetime = types.SimpleNamespace(now=lambda: _Now)
center.date = types.SimpleNamespace(today=lambda: datetime.date(2026, 12, 13))

scheduled = []
center.async_call_later = lambda hass, delay, action: scheduled.append((delay, action)) or (lambda: None)


def energy_api(site_energy=5):
    # The real constructor, so a new attribute in __init__ can't break this test.
    signals = []
    entry = types.SimpleNamespace(
        data={const.CONF_SESSION: {center.CONF_URL: "https://x", "access-token": "T"}},
        options={},
    )
    hass = types.SimpleNamespace(
        async_create_task=lambda coro: asyncio.ensure_future(coro),
        config=types.SimpleNamespace(components=set()),
    )
    api = center.BestinCenterAPI(
        hass, entry, {}, "hub", const.SMART_HOME_2,
        lambda signal, device: signals.append(signal),
    )
    api.signals = signals
    api.site_energy = site_energy
    api.session = _Session()
    api._v2_headers = lambda: {}
    return api


def readings(api):
    return {d.info.device_id: d.info.state for d in api.devices.values()}


api = energy_api()
asyncio.run(api.fetch_v2_energy())
check("reads the app's energy path, then the daily rows", api.session.urls, [
    "https://x" + const.V2_ENERGY_PATH,
    "https://x/v2/api/meter/daily/energies?skip=0&limit=62",
])
check("ten sensors, this home and complex average per kind, and today", readings(api), {
    "bestin_energy_1_mine_elec": 86.2, "bestin_energy_1_avg_elec": 115.0,
    "bestin_energy_1_mine_water": 2.6, "bestin_energy_1_avg_water": 3.942,
    "bestin_energy_1_mine_gas": 0.7, "bestin_energy_1_avg_gas": 0.737,
    "bestin_energy_1_mine_hwater": 1.4, "bestin_energy_1_avg_hwater": 4.236,
    "bestin_energy_1_mine_heat": 0.14, "bestin_energy_1_avg_heat": 0.161,
    "bestin_energy_1_today_elec": 6.6,
})
check("all are sensors", {d.domain for d in api.devices.values()}, {"sensor"})
check("sensor platform notified", set(api.signals), {const.NEW_SENSOR})
check("electricity is neighbor avg, the rest complex avg",
      sorted(d.info.name for d in api.devices.values()), sorted([
          "Electricity", "Electricity (neighbor avg)", "Cold water", "Cold water (complex avg)",
          "Gas", "Gas (complex avg)", "Hot water", "Hot water (complex avg)",
          "Heating", "Heating (complex avg)", "Electricity today"]))
check("sub-types as on the iPark app route",
      api.devices["bestin_energy_1_mine_elec"].info.device_type, "energy:mineelec")
check("no retry after a good read", scheduled, [])
api.session.urls.clear()
asyncio.run(api.fetch_v2_energy())
check("later reads take the last 3 days", api.session.urls[-1],
      "https://x/v2/api/meter/daily/energies?skip=0&limit=3")
api.session.daily = (200, DAILY[1:])
asyncio.run(api.fetch_v2_energy())
check("no row for today yet: today is 0", readings(api)["bestin_energy_1_today_elec"], 0.0)
api.session.daily = (500, None)
asyncio.run(api.fetch_v2_energy())
check("a failed daily read leaves today alone",
      readings(api)["bestin_energy_1_today_elec"], 0.0)
check("  ...and schedules no retry", scheduled, [])

api = energy_api(site_energy=3)
asyncio.run(api.fetch_v2_energy())
check("site_energy 3: electricity, water, gas only",
      sorted({k.rsplit("_", 1)[1] for k in readings(api)}), ["elec", "gas", "water"])

api = energy_api()
api.session.reply = (200, [dict(ROW, ENERGY_MONTH="11")])
asyncio.run(api.fetch_v2_energy())
check("last month's row is not shown as this month: zeros",
      {v for k, v in readings(api).items() if "today" not in k}, {0.0})
check("  ...for every kind", len(readings(api)), 11)
check("a missing month is not a failure", scheduled, [])

class _Levels(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append((record.levelname, record.getMessage()))


levels = _Levels()
center.LOGGER.addHandler(levels)
center.LOGGER.setLevel(logging.DEBUG)
api = energy_api()
api.session.reply = (500, None)
asyncio.run(api.fetch_v2_energy())
check("a failed read schedules one retry a minute later", [d for d, _ in scheduled], [60])
asyncio.run(api.fetch_v2_energy())
check("only one retry pending", len(scheduled), 1)
check("an outage warns once, then debug",
      [lvl for lvl, msg in levels.lines if msg.startswith("Could not read energy usage")],
      ["WARNING", "DEBUG"])


async def fire_retry():
    api.session.reply = (200, [ROW])
    api.feature_status_retry.pop("energy")
    scheduled.pop()[1](None)
    await asyncio.sleep(0.01)


asyncio.run(fire_retry())
check("the retry fills the sensors", readings(api)["bestin_energy_1_mine_elec"], 86.2)
check("recovery is logged once",
      [lvl for lvl, msg in levels.lines if msg == "Energy usage: read recovered"], ["INFO"])
center.LOGGER.removeHandler(levels)

print()
print("FAILED: " + ", ".join(failures) if failures else "all passed")
sys.exit(1 if failures else 0)
