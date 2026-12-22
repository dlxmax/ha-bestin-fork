"""Offline test (shelved): re-read the device list when a kind that worked shows 0.

Run with: uv run -q --with aiohttp python tests/test_list_recheck.py
"""

import asyncio
import importlib.util
import logging
import os
import sys
import types
from dataclasses import dataclass
from enum import Enum
from typing import Any

from aiohttp import web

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


def _fake(name):
    mod = types.ModuleType(name)
    mod.__getattr__ = lambda attr: _Permissive()
    sys.modules[name] = mod
    return mod


for _name in (
    "xmltodict",
    "homeassistant",
    "homeassistant.components",
    "homeassistant.components.climate",
    "homeassistant.components.climate.const",
    "homeassistant.components.light",
    "homeassistant.config_entries",
    "homeassistant.const",
    "homeassistant.core",
    "homeassistant.helpers",
    "homeassistant.helpers.event",
):
    _fake(_name)


class HVACMode(str, Enum):
    HEAT = "heat"
    OFF = "off"


climate_const = sys.modules["homeassistant.components.climate.const"]
climate_const.HVACMode = HVACMode
climate_const.ATTR_HVAC_MODE = "hvac_mode"
climate_const.SERVICE_SET_TEMPERATURE = "set_temperature"
climate_const.ATTR_CURRENT_TEMPERATURE = "current_temperature"

ha_const = sys.modules["homeassistant.const"]
for _key in ("CONF_IP_ADDRESS", "CONF_USERNAME", "CONF_PASSWORD", "CONF_UUID",
             "CONF_SCAN_INTERVAL", "CONF_URL"):
    setattr(ha_const, _key, _key.lower().removeprefix("conf_"))
ha_const.ATTR_STATE = "state"
ha_const.ATTR_UNIT_OF_MEASUREMENT = "unit_of_measurement"
ha_core = sys.modules["homeassistant.core"]
ha_core.callback = lambda func: func
ha_core.CoreState = types.SimpleNamespace(running="running", starting="starting")

pkg = types.ModuleType("bst")
pkg.__path__ = [REPO]
sys.modules["bst"] = pkg
for _name in ("bst.const", "bst.controller", "bst.until"):
    _fake(_name)
LOGGER = logging.getLogger("test")
bst_const = sys.modules["bst.const"]
bst_const.LOGGER = LOGGER
bst_const.CONF_SESSION = "session"
bst_const.BRAND_PREFIX = "bestin"
bst_const.FEATURE_STATUS_RETRY_SECONDS = 60
bst_const.READ_BACKOFF_THRESHOLD = 5
bst_const.READ_BACKOFF_SECONDS = 3600
bst_const.DEFAULT_SCAN_INTERVAL = 30
bst_const.V2_USER_AGENT = "test"
bst_const.SMART_HOME_1 = "Smart Home 1.0"
for _key, _val in (("SPEED_STR_LOW", "low"), ("SPEED_STR_MEDIUM", "mid"),
                   ("SPEED_STR_HIGH", "high")):
    setattr(bst_const, _key, _val)


@dataclass
class DeviceInfo:
    device_type: str
    name: str
    room: str
    state: Any
    device_id: str


@dataclass
class DeviceProfile:
    enqueue_command: Any
    domain: str
    unique_id: str
    info: DeviceInfo

    def update_callbacks(self):
        pass


bst_const.DeviceInfo = DeviceInfo
bst_const.DeviceProfile = DeviceProfile
bst_const.MAIN_DEVICES = []
bst_const.CENTER_PLATFORM_MAP = {
    "thermostat": "climate", "light": "light", "ventil": "fan", "gas": "switch",
}
bst_const.CENTER_V2_PLATFORM_MAP = bst_const.CENTER_PLATFORM_MAP
bst_const.PLATFORM_SIGNAL_MAP = {p: p for p in ("climate", "light", "fan", "switch")}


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


SHORT = [{"name": "light", "quantity": 0}, {"name": "electric", "quantity": 0},
         {"name": "gas", "quantity": 1}, {"name": "aircon", "quantity": 0}]
FULL = [{"name": "light", "quantity": 2}, {"name": "electric", "quantity": 1},
        {"name": "gas", "quantity": 1}, {"name": "aircon", "quantity": 0}]
server = {"features": SHORT}
seen: list[str] = []


async def list_handler(request):
    seen.append(request.path_qs)
    return web.json_response({"result": "ok", "features": server["features"]})


async def feature_handler(request):
    seen.append(f"{request.method} {request.path_qs}")
    name = request.match_info["name"]
    if name == "light":
        return web.json_response({"result": "ok", "units": [
            {"unit": "light1", "state": "on", "dimming": "null", "color": "null"}]})
    if name == "gas":
        return web.json_response({"result": "ok", "units": [{"unit": "gas1", "state": "off"}]})
    return web.json_response({"result": "ok", "units": []})


async def main():
    app = web.Application()
    app.router.add_get("/v2/api/features/apply", list_handler)
    app.router.add_route("*", "/v2/api/features/{name}/{room}/apply", feature_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    class Entry:
        entry_id = "ENTRY"
        data = {"uuid": "UUID",
                "session": {"url": f"http://127.0.0.1:{port}", "access-token": "TOKEN"}}
        options = {}

    class Hass:
        state = "running"
        states = types.SimpleNamespace(get=lambda entity_id: None)
        loop = property(lambda self: asyncio.get_running_loop())

        def create_task(self, coro):
            return asyncio.ensure_future(coro)

        async_create_task = create_task

    registry = [types.SimpleNamespace(unique_id=u) for u in (
        "bestin_light_1_1-abcd", "bestin_light_2_1-abcd",
        "bestin_electric_1_standbycut_1-abcd", "bestin_gas_1_1-abcd",
        "bestin_energy_1_today_elec-abcd",
        "bestin_livinglight_1_1-abcd", "bestin_thermostat_1-abcd",
    )]
    center.er = types.SimpleNamespace(
        async_get=lambda hass: "REG",
        async_entries_for_config_entry=lambda reg, entry_id: (
            registry if entry_id == "ENTRY" else []),
    )
    scheduled = []
    cancelled = []

    def call_later(hass, delay, action):
        scheduled.append((delay, action))
        return lambda: cancelled.append(delay)

    center.async_call_later = call_later
    center.READ_GAP_SECONDS = 0

    async def fire():
        delay, action = scheduled.pop(0)
        action(None)
        for _ in range(20):
            await asyncio.sleep(0)
        await asyncio.sleep(0.05)
        return delay

    api = center.BestinCenterAPI(Hass(), Entry(), {}, "hub", "Smart Home 2.0", lambda *a: None)

    server["features"] = FULL
    await api.fetch_feature_list()
    check("a normal list schedules nothing", [d for d, _ in scheduled], [])
    api.features_list = []
    seen.clear()

    server["features"] = SHORT
    cap = []

    class H(logging.Handler):
        def emit(self, record):
            cap.append((record.levelno, record.getMessage()))

    LOGGER.addHandler(H())
    LOGGER.setLevel(logging.DEBUG)
    await api.fetch_feature_list()
    check("only kinds with entities count", api._short_kinds(), {"light", "electric"})
    check("first re-read in 5 min", [d for d, _ in scheduled], [300])
    warns = [m for lvl, m in cap if lvl == logging.WARNING and "device list shows 0" in m]
    check("one warning", len(warns), 1)

    seen.clear()
    check("fires at 5 min", await fire(), 300)
    check("one list read, nothing else", seen, ["/v2/api/features/apply"])
    check("then 15 min", [d for d, _ in scheduled], [900])
    check("fires at 15 min", await fire(), 900)
    check("then hourly", [d for d, _ in scheduled], [3600])
    await fire()
    check("still hourly", [d for d, _ in scheduled], [3600])

    server["features"] = FULL
    seen.clear()
    await fire()
    check("returned kinds read at once, GETs only", seen, [
        "/v2/api/features/apply",
        "GET /v2/api/features/light/1/apply",
        "GET /v2/api/features/light/2/apply",
        "GET /v2/api/features/electric/1/apply",
    ])
    check("re-reads stop", scheduled, [])
    check("list entries replaced in place", api.features_list, FULL)
    check("light entity is back", "bestin_light_1_1" in api.devices, True)

    # 이슈 보고처럼 거실 조명과 난방이 0으로 나왔다가 돌아와요.
    # As reported: living-room light and heating show 0, then return.
    api.features_list = []
    api._list_rechecks = 0
    server["features"] = [{"name": "livinglight", "quantity": 0},
                          {"name": "thermostat", "quantity": 0},
                          {"name": "gas", "quantity": 1}]
    await api.fetch_feature_list()
    check("livinglight and thermostat count", api._short_kinds(),
          {"livinglight", "thermostat"})
    back = [{"name": "livinglight", "quantity": 3},
            {"name": "thermostat", "quantity": 4},
            {"name": "gas", "quantity": 1}]
    server["features"] = back
    seen.clear()
    await fire()
    check("livinglight read once, heating waits for the scan", seen, [
        "/v2/api/features/apply",
        "GET /v2/api/features/livinglight/1/apply",
    ])
    check("heating back in the list", api.features_list, back)
    check("re-reads stop again", scheduled, [])

    api.features_list = []
    server["features"] = SHORT
    api._list_rechecks = 0
    await api.fetch_feature_list()
    check("pending again", [d for d, _ in scheduled], [300])
    await api.stop()
    check("stop cancels the pending re-read", cancelled, [300])
    check("nothing left pending", api._list_recheck_unsub, None)

    await runner.cleanup()
    if not api.session.closed:
        await api.session.close()


asyncio.run(main())
if failures:
    print(f"\n{len(failures)} failed: {failures}")
    sys.exit(1)
print("\nall passed")
