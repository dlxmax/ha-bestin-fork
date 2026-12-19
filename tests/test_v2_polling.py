"""Offline test: 2.0 read timing taken over from the iPark app route.

1. Backoff: a read that has never worked and fails READ_BACKOFF_THRESHOLD
   times in a row drops to once an hour, with one INFO line. A read that has
   worked before is never slowed down. One good read clears the backoff.
2. Thermostats leave the 30 min pass: every room is read on the first pass,
   then every 30 min, heating or not. A command from HA pulls that room's
   next read to 5 min. A row outside 5-40 (not a room) is not read again.
3. Energy is read at 10 past each hour, not on every pass.
4. Room temperature sensors: a mapped room shows the sensor and keeps the
   wallpad reading as wallpad_temperature; while HA is starting a missing
   sensor keeps the previous value, while running it falls back to the
   wallpad.

Uses real aiohttp against a local test server, Home Assistant stubbed.
Run with: uv run --with aiohttp python tests/test_v2_polling.py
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

# 방 상태: room1 난방 중, room2 꺼짐, room3 은 방이 아닌 줄 (63).
# Room states: room1 heating, room2 off, room3 a non-room row (63).
server = {
    "ventil_ok": False,
    "gas_ok": True,
    "rooms": {"room1": "on/23/22", "room2": "off/20/21", "room3": "on/63/63"},
}
seen: list[str] = []
puts: list[dict] = []


async def feature_handler(request):
    name = request.match_info["name"]
    seen.append(request.path_qs)
    if request.method == "PUT":
        body = await request.json()
        puts.append(body)
        if name == "thermostat" and body.get("unit") in server["rooms"]:
            # 적용해요 (현재 온도는 그대로). / Apply it, keeping the current temperature.
            current = server["rooms"][body["unit"]].split("/")[-1]
            server["rooms"][body["unit"]] = f"{body['state']}/{current}"
        return web.json_response({"result": "ok"})
    if name == "ventil":
        if not server["ventil_ok"]:
            return web.json_response({"result": "fail", "units": None})
        return web.json_response({"result": "ok", "units": [{"unit": "ventil", "state": "off"}]})
    if name == "gas":
        if not server["gas_ok"]:
            return web.json_response({"result": "fail", "units": None})
        return web.json_response({"result": "ok", "units": [{"unit": "gas1", "state": "off"}]})
    if name == "thermostat":
        unit = request.query.get("unit")
        return web.json_response({"result": "ok", "units": [
            {"unit": unit, "state": server["rooms"][unit]}]})
    return web.json_response({"result": "ok", "units": []})


class State:
    def __init__(self, state):
        self.state = state
        self.attributes = {}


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
        options = {"room_temp_sensor_1": "sensor.room1"}

    sensors = {"sensor.room1": State("21.4")}

    class Hass:
        state = "running"
        states = types.SimpleNamespace(get=lambda entity_id: sensors.get(entity_id))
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
    cap = _Capture()
    LOGGER.addHandler(cap)
    LOGGER.setLevel(logging.DEBUG)

    # --- 1. backoff --------------------------------------------------------
    for _ in range(4):
        await api.fetch_feature_status("ventil", 1)
    check("4 failures: not backed off yet", api.read_next_try, {})
    await api.fetch_feature_status("ventil", 1)
    check("5 failures: no more reads until a restart", api.read_next_try, {"ventil/1": math.inf})
    check("one WARNING says so", len(cap.of(logging.WARNING, "until Home Assistant restarts")), 1)
    scheduled.clear()
    api.feature_status_retry.clear()
    seen.clear()
    await api.process_features([{"name": "ventil", "quantity": 1}])
    check("a backed-off read is skipped by the pass", seen, [])
    await api.fetch_feature_status("ventil", 1)
    check("a backed-off read gets no 60 s retry", scheduled, [])
    clock.t += 3601
    seen.clear()
    await api.process_features([{"name": "ventil", "quantity": 1}])
    check("still skipped after an hour", seen, [])
    server["ventil_ok"] = True
    await api._fetch_feature_status("ventil", 1)
    check("a good read (as after a command) clears it", api.read_next_try, {})
    check("one INFO on the way back", len(cap.of(logging.INFO, "back to normal reads")), 1)

    await api.fetch_feature_status("gas", 1)
    server["gas_ok"] = False
    for _ in range(7):
        await api.fetch_feature_status("gas", 1)
        api.feature_status_retry.clear()
    check("a read that worked before is never backed off", "gas/1" in api.read_next_try, False)

    # --- 2. thermostats ----------------------------------------------------
    features = [{"name": "thermostat", "quantity": 1, "division": "3"},
                {"name": "light", "quantity": 1}]
    seen.clear()
    await api.process_features(features)
    check("first pass reads every room", [p for p in seen if "thermostat" in p], [
        "/v2/api/features/thermostat/1/apply?unit=room1",
        "/v2/api/features/thermostat/1/apply?unit=room2",
        "/v2/api/features/thermostat/1/apply?unit=room3",
    ])
    check("the 63 row is not a room", api.thermostat_ignored, {"3"})
    now = clock.t
    check("heating room due in 30 min", api.thermostat_next["thermostat/1/room1"], now + 1800)
    check("room that is off due in 30 min", api.thermostat_next["thermostat/1/room2"], now + 1800)

    seen.clear()
    await api.process_features(features)
    check("the 30 min pass leaves thermostats alone", seen, ["/v2/api/features/light/1/apply"])
    check("the 63 row drops out", [r[2] for r in api.thermostat_reads], ["room1", "room2"])

    seen.clear()
    clock.t = now + 1799
    await api.read_due_thermostats()
    check("nothing due before 30 min, not even the heating room", seen, [])
    clock.t = now + 1800
    await api.read_due_thermostats()
    check("30 min: both rooms", seen, [
        "/v2/api/features/thermostat/1/apply?unit=room1",
        "/v2/api/features/thermostat/1/apply?unit=room2",
    ])

    api.thermostat_step = 1.0
    await api.request_feature_command("thermostat", 2, None, "on/23")
    check("a command pulls the room's next read to 5 min",
          api.thermostat_next["thermostat/1/room2"], clock.t + 300)

    api.thermostat_running = True
    seen.clear()
    clock.t += 3600
    await api.read_due_thermostats()
    check("a tick is skipped while one is running", seen, [])
    api.thermostat_running = False

    # --- 4. room sensors (room 1 is mapped) ------------------------------
    room1 = api.devices["bestin_thermostat_1"].info.state
    check("mapped room shows the sensor", room1["current_temperature"], 21.4)
    check("and keeps the wallpad reading", room1["wallpad_temperature"], 22.0)
    check("and names the sensor", room1["temperature_sensor"], "sensor.room1")
    check("an unmapped room shows the wallpad",
          api.devices["bestin_thermostat_2"].info.state["current_temperature"], 21.0)
    api._room_sensor_changed(types.SimpleNamespace(
        data={"entity_id": "sensor.room1", "new_state": State("20.9")}))
    check("a sensor change shows at once",
          api.devices["bestin_thermostat_1"].info.state["current_temperature"], 20.9)
    Hass.state = "starting"
    api._room_sensor_changed(types.SimpleNamespace(
        data={"entity_id": "sensor.room1", "new_state": State("unavailable")}))
    check("sensor missing while HA starts: keep the last value",
          api.devices["bestin_thermostat_1"].info.state["current_temperature"], 20.9)
    Hass.state = "running"
    api._room_sensor_changed(types.SimpleNamespace(
        data={"entity_id": "sensor.room1", "new_state": State("unavailable")}))
    # 마지막 값을 둬요. 한 시간 뒤부터 월패드 추정값으로 넘어가요.
    # The last value holds; after an hour the wallpad estimate takes over.
    check("sensor dead while HA runs: hold the last value",
          api.devices["bestin_thermostat_1"].info.state["current_temperature"], 20.9)
    # 기기 페이지에서 온도계를 바꾸면 다시 불러오지 않고 바로 / The device
    # page switches the thermometer at once, without a reload.
    followed, dropped = [], []
    center.async_track_state_change_event = lambda hass, ids, action: followed.append(
        ids) or (lambda: dropped.append(ids))
    check("rooms with a thermometer and a duty cycle", api.room_settings(), (True, True))
    api.set_room_sensor(1, None)
    room1 = api.devices["bestin_thermostat_1"].info.state
    check("picking the wallpad shows the wallpad",
          (room1["current_temperature"], "temperature_sensor" in room1,
           "wallpad_temperature" in room1, api.room_sensors.get(1)),
          (22.0, False, False, None))
    check("  ...and the duty cycle drops the sensor", api.duty_cycle.get_room(1) is None
          or api.duty_cycle.get_room(1).sensor_temp is None, True)
    sensors["sensor.room1b"] = State("20.5")
    api.set_room_sensor(1, "sensor.room1b")
    check("picking a sensor follows it", followed[-1], ["sensor.room1b"])
    check("  ...and shows it at once",
          api.devices["bestin_thermostat_1"].info.state["current_temperature"], 20.5)
    api.set_room_sensor(1, "sensor.room1")
    check("switching sensors drops the old one", dropped, [["sensor.room1b"]])
    sensors["sensor.room1"] = State("21.4")
    api._room_sensor_changed(types.SimpleNamespace(
        data={"entity_id": "sensor.room1", "new_state": State("21.4")}))
    check("  ...and follows the new one",
          api.devices["bestin_thermostat_1"].info.state["current_temperature"], 21.4)
    api.set_room_sensor(2, "sensor.room1b")
    check("an unmapped room picks a sensor and shows it",
          api.devices["bestin_thermostat_2"].info.state["current_temperature"], 20.5)
    api.set_room_sensor(2, None)
    room2s = api.devices["bestin_thermostat_2"].info.state
    check("  ...and going straight back shows the wallpad again",
          (room2s["current_temperature"], "wallpad_temperature" in room2s), (21.0, False))

    # --- 5. duty cycle (room 2: wallpad 21, off, no sensor) --------------
    def room2():
        return api.devices["bestin_thermostat_2"].info.state

    check("per-room thermostats offer the duty-cycle presets", room2()["preset_modes"], ["none", "duty_cycle", "away", "frost"])
    check("and start on 'none'", room2()["preset_mode"], "none")
    puts.clear()
    seen.clear()
    sys.modules[type(api.duty_cycle).__module__].VERIFY_DELAY_S = 0
    await api.enqueue_command("bestin_thermostat_2", None, preset_mode="duty_cycle")
    check("picking duty_cycle sends nothing yet", puts, [])
    check("the preset shows at once", (room2()["preset_mode"], room2()["set_temperature"]),
          ("duty_cycle", 22.0))
    await api.duty_cycle._tick()
    # 22 - 21 = 1 °C 아래, 비례대 2 °C → 50 %, 첫 결정이라 바로 켜요 (21 + 1).
    # 1 °C below 22 with a 2 °C band → 50 %, first decision: on, carrying the
    # wall setpoint (23, from the HA command above) unchanged.
    check("the tick sends on with the wall setpoint unchanged", puts,
          [{"unit": "room2", "state": "on/23"}])
    check("an on is not read back", seen, ["/v2/api/features/thermostat/1/apply"])
    # 기본 펄스 3분, 50 % → 휴지는 최소 15분. Default 3 min pulse, 50 % → 15 min rest floor.
    check("the duty cycle shows as attributes",
          (room2()["duty_cycle_phase"], room2()["duty_cycle_pct"],
           room2()["duty_cycle_valve_open_s"], room2()["duty_cycle_rest_s"]),
          ("on", 50.0, 180, 900))
    check("a duty-cycled room counts as heating", api._thermostat_heating("room2"), True)
    check("the pulse logs at debug only",
          (len(cap.of(logging.INFO, "Duty cycle: room2=on/23")),
           len(cap.of(logging.DEBUG, "Duty cycle: room2=on/23"))), (0, 1))
    server["rooms"]["room2"] = "on/23/21"
    await api.fetch_feature_status("thermostat", 1, "room2")
    check("a read shows the user's setpoint, not the pulse",
          (room2()["set_temperature"], room2()["preset_mode"]), (22.0, "duty_cycle"))
    puts.clear()
    await api.enqueue_command("bestin_thermostat_2", None, room="on/24/21")
    check("a new setpoint goes to the controller, not the wallpad",
          (puts, room2()["set_temperature"], api.duty_cycle.get_room(2).user_setpoint),
          ([], 24.0, 24.0))
    await api.enqueue_command("bestin_thermostat_2", None, room="off/24")
    check("turning off carries the wall setpoint, not the target", puts,
          [{"unit": "room2", "state": "off/23"}])
    check("and pauses the preset", (api.duty_cycle.is_active_for(2), room2()["preset_mode"]),
          (False, "duty_cycle"))
    check("its attributes go", "duty_cycle_phase" in room2(), False)
    puts.clear()
    await api.enqueue_command("bestin_thermostat_2", None, room="on/23/21")
    check("turning on resumes it without a passthrough command",
          (puts, api.duty_cycle.is_active_for(2), room2()["set_temperature"]), ([], True, 23.0))
    # 쉬는 중 벽에서 켜고 25도로: 다시 돌고, 25 는 월패드 설정 온도로만 남아요.
    # On at the wall at 25 while paused: it resumes, and 25 stays only the
    # wall setpoint; the HA target is unchanged.
    api.duty_cycle.turn_off(2, 23.0)
    # 끄기가 먹은 걸 읽은 뒤에 벽에서 켜요 / The off is read back first, then
    # someone turns the room on at the wall.
    server["rooms"]["room2"] = "off/23/21"
    await api.fetch_feature_status("thermostat", 1, "room2")
    server["rooms"]["room2"] = "on/25/21"
    await api.fetch_feature_status("thermostat", 1, "room2")
    check("on at the wall resumes; a new wall setpoint isn't the target",
          (api.duty_cycle.is_active_for(2), room2()["set_temperature"],
           room2()["duty_cycle_wall_setpoint"]), (True, 23.0, 25.0))
    puts.clear()
    await api.enqueue_command("bestin_thermostat_2", None, preset_mode="none")
    check("'none' turns on at 22", puts, [{"unit": "room2", "state": "on/22"}])
    server["rooms"]["room2"] = "off/20/21"
    await api.fetch_feature_status("thermostat", 1, "room2")
    check("restore after a restart", api.restore_duty_cycle_state("2", "boost", None, True), True)
    check("an old preset restores as the duty cycle at its temperature", (room2()["preset_mode"], room2()["set_temperature"]),
          ("duty_cycle", 23.0))
    await api.duty_cycle._tick()
    server["rooms"]["room3"] = "off/22/20"
    await api.fetch_feature_status("thermostat", 1, "room3")
    check("an off room restores paused, and the card shows its preset",
          (api.restore_duty_cycle_state("3", "comfort", 21.0, False),
           api.duty_cycle.is_active_for(3), api.devices["bestin_thermostat_3"].info.state["preset_mode"],
           api.devices["bestin_thermostat_3"].info.state["set_temperature"]),
          (True, False, "duty_cycle", 21.0))
    # HA 가 엔티티를 추가하면서 바로 복원하는 경우 (재로드 때 그랬어요).
    # HA restores while the entity is being added (as on a reload).
    def add_and_restore(signal, device):
        if device.unique_id.startswith("bestin_thermostat_4"):
            # 엔티티는 만들어질 때 먼저 등록돼요. / The entity registers first.
            api.entity_groups.setdefault(device.domain, set()).add(device.unique_id)
            api.restore_duty_cycle_state("4", "comfort", 22.0, False)

    api.add_device_callback = add_and_restore
    server["rooms"]["room4"] = "off/22/20"
    await api.fetch_feature_status("thermostat", 1, "room4")
    room4 = api.devices["bestin_thermostat_4"].info.state
    check("a restore while the entity is added is not overwritten by the read",
          (room4["preset_mode"], room4.get("duty_cycle_pct"), room4["set_temperature"]),
          ("duty_cycle", None, 22.0))
    api.add_device_callback = lambda *a: None

    # --- 3. energy ---------------------------------------------------------
    energy_reads = []

    async def fake_energy():
        energy_reads.append(1)

    api.fetch_v2_energy = fake_energy
    api.site_energy = 5
    api.site_categories = set()
    api.features_list = [{"name": "light", "quantity": 1}]
    await api._v2_device_status()
    check("the 30 min pass doesn't read energy", energy_reads, [])
    await api.read_energy_on_the_hour()
    check("the hourly read does", energy_reads, [1])

    timers = []
    center.async_track_time_change = lambda hass, action, **kw: timers.append(("change", kw)) or (lambda: None)
    center.async_track_time_interval = lambda hass, action, interval: timers.append(
        ("interval", interval.total_seconds())) or (lambda: None)
    center.async_track_state_change_event = lambda hass, ids, action: timers.append(
        ("sensors", ids)) or (lambda: None)

    async def noop(*a):
        return None

    api._v2_refresh_session = noop
    api._v2_device_status = noop
    await api.start()
    check("energy at 10 past each hour", ("change", {"minute": 10, "second": 0}) in timers, True)
    check("thermostats checked every minute", ("interval", 60.0) in timers, True)
    check("room sensors followed", ("sensors", ["sensor.room1"]) in timers, True)
    await asyncio.sleep(0)

    LOGGER.removeHandler(cap)
    puts.clear()
    await api.stop()
    check("stopping sends nothing (a pulsing room is left to the wall unit)", puts, [])
    await runner.cleanup()


asyncio.run(main())
print("\nall passed" if not failures else f"\nFAILURES: {failures}")
sys.exit(1 if failures else 0)
