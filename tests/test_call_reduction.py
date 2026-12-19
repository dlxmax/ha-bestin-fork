"""Offline test: fewer calls to the 2.0 complex server.

1. A refusal (401/403/429) pauses every read and command, except the off
   that closes an open valve; each refusal in a row waits longer; the end of
   the pause renews the token first; a good reply resets the wait.
2. Frequent reads: picked devices get their own short schedule and leave the
   regular update; picked thermostats use that interval, the rest 30 min.
3. The check read after a duty-cycle off counts as the room's regular read.
4. Calls are counted for diagnostics, and the options form gets an estimate.
5. A duty-cycle pulse that fails raises, so the controller backs off.

Uses real aiohttp against a local test server, Home Assistant stubbed.
Run with: uv run --with aiohttp python tests/test_call_reduction.py
"""

import asyncio
import importlib.util
import logging
import math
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
bst_const.CONF_CAR_POLL = "car_poll"
bst_const.CAR_POLL_OFF = "off"
bst_const.CAR_POLL_FAST = "fast"
bst_const.DEFAULT_CAR_POLL = "regular"
bst_const.CAR_FAST_POLL_SECONDS = 120
bst_const.V2_ACCOUNT_REFRESH_MINUTES = 50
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


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records: list[tuple[int, str]] = []

    def emit(self, record):
        self.records.append((record.levelno, record.getMessage()))

    def of(self, level, needle):
        return [m for lvl, m in self.records if lvl == level and needle in m]


class Clock:
    """center.py 의 time.monotonic 대신 / Stands in for time.monotonic."""
    t = 1000.0

    def monotonic(self):
        return self.t


clock = Clock()
center.time = clock

server = {"status": 200, "put_result": "ok"}
seen: list[str] = []
puts: list[dict] = []


async def feature_handler(request):
    name = request.match_info["name"]
    seen.append(request.path_qs)
    if server["status"] != 200:
        return web.json_response({"msg": "Unauthorized"}, status=server["status"])
    if request.method == "PUT":
        puts.append(await request.json())
        return web.json_response({"result": server["put_result"]})
    if name == "thermostat":
        unit = request.query.get("unit")
        return web.json_response({"result": "ok", "units": [{"unit": unit, "state": "off/25/21"}]})
    if name == "livinglight":
        return web.json_response({"result": "ok", "units": [{"unit": "switch1", "state": "off"}]})
    return web.json_response({"result": "ok", "units": []})


async def main():
    app = web.Application()
    app.router.add_route("*", "/v2/api/features/{name}/{room}/apply", feature_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    class Entry:
        data = {"uuid": "UUID",
                "session": {"url": f"http://127.0.0.1:{port}", "access-token": "TOKEN"}}
        options = {"frequent_reads": ["livinglight/1", "thermostat/1/room2"],
                   "frequent_minutes": 5}

    class Hass:
        state = "running"
        states = types.SimpleNamespace(get=lambda entity_id: None)
        loop = property(lambda self: asyncio.get_running_loop())

        def create_task(self, coro):
            return asyncio.ensure_future(coro)

        async_create_task = create_task

    scheduled = []
    center.async_call_later = lambda hass, delay, action: (
        scheduled.append((delay, action)) or (lambda: None)
    )
    center.READ_GAP_SECONDS = 0

    api = center.BestinCenterAPI(Hass(), Entry(), {}, "hub", "Smart Home 2.0", lambda *a: None)
    api.thermostat_step = 1.0
    cap = _Capture()
    LOGGER.addHandler(cap)
    LOGGER.setLevel(logging.DEBUG)
    features = [{"name": "thermostat", "quantity": 1, "division": "2"},
                {"name": "livinglight", "quantity": 1},
                {"name": "gas", "quantity": 1}]

    # --- 2. frequent reads -------------------------------------------------
    check("the option is read", (api.frequent_reads, api.frequent_s),
          ({"livinglight/1", "thermostat/1/room2"}, 300))
    seen.clear()
    await api.process_features(features)
    check("the regular update leaves the picked light out", seen, [
        "/v2/api/features/gas/1/apply",
        "/v2/api/features/thermostat/1/apply?unit=room1",
        "/v2/api/features/thermostat/1/apply?unit=room2",
    ])
    now = clock.t
    check("a picked thermostat is due in 5 min, the other in 30",
          (api.thermostat_next["thermostat/1/room1"], api.thermostat_next["thermostat/1/room2"]),
          (now + 1800, now + 300))
    seen.clear()
    await api.read_due_frequent()
    check("the frequent tick reads the picked light", seen, ["/v2/api/features/livinglight/1/apply"])
    seen.clear()
    clock.t = now + 299
    await api.read_due_frequent()
    await api.read_due_thermostats()
    check("nothing before 5 min", seen, [])
    clock.t = now + 300
    await api.read_due_frequent()
    await api.read_due_thermostats()
    check("at 5 min: the light and the picked room only", seen, [
        "/v2/api/features/livinglight/1/apply",
        "/v2/api/features/thermostat/1/apply?unit=room2",
    ])
    check("choices name every read", api.frequent_read_choices(), {
        "livinglight/1": "Lights", "gas/1": "Gas valve",
        "thermostat/1/room1": "Heating, room 1", "thermostat/1/room2": "Heating, room 2",
    })
    check("  ...in Korean too", api.frequent_read_choices(True)["thermostat/1/room1"], "난방 1번 방")

    # --- 3. the check read after an off -------------------------------------
    seen.clear()
    clock.t = now + 600
    await api._read_room_now(1)
    check("the check read reads the room", seen, ["/v2/api/features/thermostat/1/apply?unit=room1"])
    check("  ...and the next regular read is 30 min after it",
          api.thermostat_next["thermostat/1/room1"], clock.t + 1800)

    # --- 4. counts and the estimate -----------------------------------------
    counts = api.call_counts()
    check("calls are counted", counts["last_hour"], counts["last_24h"])
    # 3 in the regular update, 1 + 2 frequent, 1 check read
    check("  ...every one, once", counts["last_24h"], 7)
    check("  ...by clock hour", sum(counts["by_hour"].values()), counts["last_24h"])
    # gas hourly (1) + car entries (1) + room 1 twice an hour (2) + light and
    # room 2 every 5 min (24) + token (60/50) = 29
    check("estimate with the saved options", api.estimate_calls_per_hour(Entry.options), 29)
    check("estimate with nothing picked",
          api.estimate_calls_per_hour({"car_poll": "off"}), 1 + 1 + 2 + 2 + 1)
    check("diagnostics carry the counts", "calls" in api.diagnostics_snapshot(), True)

    # --- 5. a failed pulse raises -------------------------------------------
    server["put_result"] = "fail"
    try:
        await api.request_feature_command("thermostat", 1, "room1", "on/25", pulse=True)
        raised = False
    except Exception:
        raised = True
    check("a pulse the server fails raises", raised, True)
    server["put_result"] = "ok"

    # --- 1. a refusal pauses everything --------------------------------------
    refreshed = []

    async def refresh(now=None):
        refreshed.append(server["status"])

    api._refresh_session_fn = refresh
    scheduled.clear()
    server["status"] = 401
    seen.clear()
    clock.t += 1800
    await api.read_due_thermostats()
    check("a refusal stops the pass at the first read", len(seen), 1)
    check("  ...pauses", api.holding(), True)
    check("  ...for 5 min", [d for d, _ in scheduled], [300])
    check("  ...one warning", len(cap.of(logging.WARNING, "refused a request (HTTP 401)")), 1)
    check("  ...no 60 s retry", api.feature_status_retry, {})
    seen.clear()
    clock.t += 3600
    clock.t -= 3600   # still inside the pause
    await api.read_due_thermostats()
    await api.read_due_frequent()
    await api._v2_device_status()
    await api.read_energy_on_the_hour()
    await api._read_room_now(1)
    check("  ...nothing is read meanwhile", seen, [])
    try:
        await api.request_feature_command("thermostat", 1, "room1", "on/25", pulse=True)
        opened = True
    except Exception:
        opened = False
    check("  ...a pulse can't open a valve", (opened, seen), (False, []))
    server["status"] = 200
    await api.request_feature_command("thermostat", 1, "room1", "off/25", pulse=True)
    check("  ...but the off that closes one goes out", puts[-1], {"unit": "room1", "state": "off/25"})
    check("  ...the controller sees the link as down", api.duty_cycle._link_up(), False)

    clock.t += 301
    server["status"] = 401
    _, end = scheduled[-1]
    scheduled.clear()
    end(None)
    await asyncio.sleep(0.05)
    check("the pause ends by renewing the token first", refreshed, [401])
    seen.clear()
    await api.read_due_thermostats()
    check("a second refusal in a row waits 10 min", [d for d, _ in scheduled], [600])
    clock.t += 601
    server["status"] = 200
    _, end = scheduled[-1]
    scheduled.clear()
    end(None)
    await asyncio.sleep(0.05)
    check("  ...and reads resume", api.holding(), False)
    clock.t += 1800
    await api.read_due_thermostats()
    check("a good reply resets the wait", api._refusals, 0)
    server["status"] = 429
    clock.t += 1800
    await api.read_due_thermostats()
    check("  ...so the next refusal waits 5 min again (429 too)",
          [d for d, _ in scheduled], [300])

    LOGGER.removeHandler(cap)
    await runner.cleanup()


asyncio.run(main())
print("\nall passed" if not failures else f"\nFAILURES: {failures}")
sys.exit(1 if failures else 0)
