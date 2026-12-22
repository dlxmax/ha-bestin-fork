"""Offline test: 2.0 car entries (event entity).

GET /v2/api/cars lists the complex's car records for this home, newest
first. car_mode follows the official app's table: 1 entered, 2 exited,
3 parked. The first run fires the whole list, later reads (and the first
read after a restart) only records newer than the stored id, oldest first.
Each record also fires a bestin_car bus event for the logbook. Plates never
reach the log or reports.
All plates here are made up.

Run with: uv run --with aiohttp python tests/test_v2_cars.py
"""

import asyncio
import enum
import importlib.util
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
    "homeassistant.components.event",
    "homeassistant.components.logbook",
    "homeassistant.helpers.entity",
    "homeassistant.helpers.entity_platform",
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
_registry.disabled = set()
_registry.async_get_entity_id = lambda domain, platform, uid: next(
    (eid for eid, e in _registry.entities.items() if e.unique_id == uid and e.domain == domain), None)
_registry.async_get = lambda eid: types.SimpleNamespace(disabled=eid in _registry.disabled)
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

    async def text(self, errors=None):
        return "i/o timeout reaching the wallpad" if self.status >= 400 else ""


class _Session:
    def __init__(self, rows):
        self.reply = (200, rows)
        self.urls = []

    def get(self, url, headers=None):
        self.urls.append(url)
        return _Resp(*self.reply)


def row(rid, mode=1, plate="12가3456"):
    return {"id": rid, "car_num": plate, "park_loca": "정문 입주민입차",
            "car_mode": mode, "created_at": f"2026-12-12T10:{rid % 60:02d}:00+09:00"}


def car_api(rows, poll=const.CAR_POLL_REGULAR, stored=None):
    # 실제 생성자를 써서 __init__ 에 새 속성이 생겨도 이 시험이 깨지지 않아요.
    # The real constructor, so a new attribute in __init__ can't break this test.
    signals = []
    entry = types.SimpleNamespace(
        data={const.CONF_SESSION: {center.CONF_URL: "https://x", "access-token": "T"}},
        options={const.CONF_CAR_POLL: poll},
    )
    api = center.BestinCenterAPI(
        types.SimpleNamespace(), entry, {}, "hub", const.SMART_HOME_2,
        lambda signal, device: signals.append(signal),
    )
    api.signals = signals
    api.stored = {"last_id": stored}

    async def _load_id():
        return api.stored["last_id"]

    api._car_load_last_id = _load_id
    api._car_save_last_id = lambda last_id: api.stored.update(last_id=last_id)
    api.session = _Session(rows)
    api._v2_headers = lambda: {}
    return api


def car_state(api):
    device = api.devices.get("bestin_car_1")
    return device.info.state if device else "missing"


def queued(api):
    out = [(r["id"], r["event"]) for r in api.car_queue]
    api.car_queue.clear()
    return out


# --- the first run fills in the whole list -----------------------------------
api = car_api([row(30), row(20)])
asyncio.run(api.fetch_cars())
check("regular read asks for 20 records",
      api.session.urls, ["https://x" + const.V2_CARS_PATH + "?skip=0&limit=20"])
check("first run queues the whole list, oldest first", queued(api), [(20, "entered"), (30, "entered")])
check("newest id remembered and saved", (api.car_last_id, api.stored["last_id"]), (30, 30))
check("device holds the newest record", car_state(api)["id"], 30)
check("on the event platform", api.devices["bestin_car_1"].domain, "event")
check("event platform notified", api.signals, [const.NEW_EVENT])
check("unique_id as the registry check expects",
      api.devices["bestin_car_1"].unique_id, api._car_unique_id())

# --- new records queue oldest first --------------------------------------------
api.session.reply = (200, [row(33, 2, "34나5678"), row(31), row(30)])
asyncio.run(api.fetch_cars())
check("two new records, oldest first",
      [(r["id"], r["event"], r["plate"]) for r in api.car_queue],
      [(31, "entered", "12가3456"), (33, "exited", "34나5678")])
check("location and time carried", (api.car_queue[0]["location"], api.car_queue[0]["time"]),
      ("정문 입주민입차", "2026-12-12T10:31:00+09:00"))
queued(api)
check("newest id advanced and saved", (api.car_last_id, api.stored["last_id"]), (33, 33))

asyncio.run(api.fetch_cars())
check("same list again queues nothing", queued(api), [])

api.session.reply = (200, [row(35, 3), row(34, 9)])
asyncio.run(api.fetch_cars())
check("car_mode 3 is parked, unknown is skipped", queued(api), [(35, "parked")])
check("unknown record still counts as seen", api.car_last_id, 35)

# --- after a restart: only what came in while HA was off -------------------------
api = car_api([row(42), row(41), row(40)], stored=40)
asyncio.run(api.fetch_cars())
check("restart catches up from the stored id", queued(api), [(41, "entered"), (42, "entered")])
api = car_api([row(40), row(39)], stored=40)
asyncio.run(api.fetch_cars())
check("restart with nothing new queues nothing", queued(api), [])
check("  ...but the entity is still there, with the newest record", car_state(api)["id"], 40)

# --- poll modes ----------------------------------------------------------------
api = car_api([row(1)], poll=const.CAR_POLL_FAST)
asyncio.run(api.read_cars_fast())
check("fast read asks for 5 records", api.session.urls[-1].endswith("limit=5"), True)
check("fast timer reads too", (api.car_last_id, queued(api)), (1, [(1, "entered")]))

api = car_api([row(1)], poll=const.CAR_POLL_OFF)
asyncio.run(api.fetch_cars())
check("off: no request", api.session.urls, [])

api = car_api([row(1)])
_registry.entities["event.bestin_car"] = types.SimpleNamespace(
    config_entry_id="e", domain="event", unique_id=api._car_unique_id())
_registry.disabled.add("event.bestin_car")
asyncio.run(api.fetch_cars())
check("disabled entity: no request", api.session.urls, [])
_registry.disabled.clear()
del _registry.entities["event.bestin_car"]

# --- failures back off like other reads ----------------------------------------
api = car_api(None)
api.session.reply = (404, None)
for _ in range(const.READ_BACKOFF_THRESHOLD):
    asyncio.run(api.fetch_cars())
check("never-answered list backs off", "cars" in api.read_next_try, True)
calls = len(api.session.urls)
asyncio.run(api.fetch_cars())
check("backed off: no request", len(api.session.urls), calls)
check("no entity without the feature", car_state(api), "missing")

api = car_api({"error": "x"})
asyncio.run(api.fetch_cars())
check("non-list reply is a failed read", api.read_fail_streak.get("cars"), 1)

api = car_api([])
asyncio.run(api.fetch_cars())
check("empty list: no entity yet", (car_state(api), api.car_last_id), ("missing", 0))
api.session.reply = (200, [row(4)])
asyncio.run(api.fetch_cars())
check("first record later creates it", (car_state(api)["id"], queued(api)), (4, [(4, "entered")]))

api = car_api(row(6))
asyncio.run(api.fetch_cars())
check("single object reply is one record", (queued(api), api.car_last_id), ([(6, "entered")], 6))

api = car_api([row(9, 7), row(8, 2)])
asyncio.run(api.fetch_cars())
check("first run skips an unknown car_mode", (queued(api), api.car_last_id), ([(8, "exited")], 9))

# --- plates stay out of the log --------------------------------------------------
import logging


class _Grab(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.text = []

    def emit(self, record):
        self.text.append(record.getMessage())


grab = _Grab()
const.LOGGER.addHandler(grab)
const.LOGGER.setLevel(logging.DEBUG)
api = car_api([row(1)])
asyncio.run(api.fetch_cars())
api.session.reply = (200, [row(3, 9, "56다7890"), row(2, 1, "56다7890")])
asyncio.run(api.fetch_cars())
check("plate never logged", any("56다7890" in t for t in grab.text), False)
check("unknown car_mode warned with the value", any("unknown car_mode 9" in t for t in grab.text), True)
api.session.reply = (200, [row(5, 9), row(4, 1)])
grab.text.clear()
asyncio.run(api.fetch_cars())
check("unknown car_mode warned only once", any("unknown car_mode" in t for t in grab.text), False)
api = car_api(None)
api.session.reply = (500, None)
grab.text.clear()
asyncio.run(api.fetch_cars())
check("HTTP error logs what the server said",
      [t for t in grab.text if t.startswith("Could not read the car entries")],
      ["Could not read the car entries: HTTP 500 from the complex server: i/o timeout reaching the wallpad"])
api.features_list, api.register_elevator, api.site_categories = [], False, None
api.lobby_doors, api.room_sensors, api.request_events = {}, {}, []
check("snapshot has the car state",
      {k: v for k, v in api.diagnostics_snapshot()["cars"].items() if k != "poll"},
      {"last_id": None, "queued": 0})
const.LOGGER.removeHandler(grab)

# --- reports hide plates -----------------------------------------------------------
report = _load("report")
check("plate in text hidden", report.scrub_text("car 12가3456 and 123나4567"), "car *** and ***")
check("household still hidden first", report.scrub_text("101동 1203호"), "***동 ***호")
check("plate key redacted", report.scrub_obj({"plate": "12가3456"}), {"plate": report.REDACTED})

# --- cleanup when off ----------------------------------------------------------------
_registry.entities.clear()
_registry.entities.update({
    "event.bestin_car": types.SimpleNamespace(config_entry_id="e", domain="event", unique_id="bestin_car_1-ABC"),
    "button.bestin_lock": types.SimpleNamespace(config_entry_id="e", domain="button", unique_id="bestin_doorlock_1_lock-ABC"),
})
entry = types.SimpleNamespace(entry_id="e", data={}, options={const.CONF_CAR_POLL: const.CAR_POLL_REGULAR})
integration._cleanup_car_entity(None, entry)
check("regular keeps the entity", sorted(_registry.entities), ["button.bestin_lock", "event.bestin_car"])
entry.options = {const.CONF_CAR_POLL: const.CAR_POLL_OFF}
_registry.entities["event.bestin_car"].device_id = "dev_car"
_registry.entities["button.bestin_lock"].device_id = "dev_hub"
_removed_devices = []
_er.async_entries_for_device = lambda reg, device_id, include_disabled_entities=False: [
    e for e in reg.entities.values() if getattr(e, "device_id", None) == device_id]
sys.modules["homeassistant.helpers.device_registry"].async_get = lambda hass: types.SimpleNamespace(
    async_remove_device=_removed_devices.append)
integration._cleanup_car_entity(None, entry)
check("off removes only the car event", sorted(_registry.entities), ["button.bestin_lock"])
check("off removes the emptied car device", _removed_devices, ["dev_car"])

# --- the hub link is cleared from saved devices ------------------------------------------
_dr = sys.modules["homeassistant.helpers.device_registry"]
_cleared = []
_dr.async_get = lambda hass: types.SimpleNamespace(
    async_get_or_create=lambda **kw: types.SimpleNamespace(id="hub"),
    async_update_device=lambda did, **kw: _cleared.append((did, kw)))
_dr.async_entries_for_config_entry = lambda reg, eid: [
    types.SimpleNamespace(id="hub", via_device_id=None),
    types.SimpleNamespace(id="heating", via_device_id="hub"),
    types.SimpleNamespace(id="other", via_device_id="elsewhere")]
for _name in ("_merge_main_device_into_hub", "_cleanup_legacy_doorlock_subtype",
              "_cleanup_heat_supply_sensors"):
    setattr(integration, _name, lambda *a: None)
integration._register_hub_device(None, entry, types.SimpleNamespace(
    hub_id="h", wp_version="2.0", name="BESTIN", sw_version=None))
check("only links to the hub are cleared", _cleared, [("heating", {"via_device_id": None})])

# --- event entity fires per record ------------------------------------------------------
class _EventEntity:
    state = None

    def _trigger_event(self, event_type, attrs):
        self.triggered.append((event_type, attrs))

    def async_write_ha_state(self):
        pass

    def schedule_update_ha_state(self):
        pass


sys.modules["homeassistant.components.event"].EventEntity = _EventEntity
sys.modules["homeassistant.components.event"].DOMAIN = "event"


class _DevInfo(dict):
    __annotations__ = {}


sys.modules["homeassistant.helpers.device_registry"].DeviceInfo = _DevInfo
sys.modules["homeassistant.helpers.entity"].Entity = object
_load("device")
event_mod = _load("event")

bus = []


def make_entity(api):
    hub = types.SimpleNamespace(entity_groups={"event": set()}, entity_to_id={}, api=api)
    ent = event_mod.BestinCarEvent(api.devices["bestin_car_1"], hub)
    ent.triggered = []
    ent.entity_id = "event.bestin_car"
    ent.device_entry = types.SimpleNamespace(id="dev_car")
    ent.hass = types.SimpleNamespace(bus=types.SimpleNamespace(
        async_fire=lambda event_type, data: bus.append((event_type, data))))
    return ent


api = car_api([row(2), row(1, 2)])
asyncio.run(api.fetch_cars())
ent = make_entity(api)
check("named after its own device", ent._attr_name, None)
check("own device, not the hub", "car" in const.HUB_DEVICE_TYPES, False)
check("event types follow the app", ent._attr_event_types, ["entered", "exited", "parked"])
asyncio.run(ent.async_added_to_hass())
check("new entity fires the whole first list, oldest first",
      [t[0] for t in ent.triggered], ["exited", "entered"])
check("one logbook bus event per record", [(e, d["event_type"]) for e, d in bus],
      [("bestin_car", "exited"), ("bestin_car", "entered")])
check("bus event names the device, not the entity, and keeps the server time",
      ("entity_id" in bus[-1][1], bus[-1][1]["device_id"], bus[-1][1]["time"]),
      (False, "dev_car", "2026-12-12T10:02:00+09:00"))
check("queue drained", len(api.car_queue), 0)
ent.triggered.clear()
bus.clear()
api.session.reply = (200, [row(3, 2, "78라1234"), row(2)])
asyncio.run(api.fetch_cars())
check("new record triggers one event", ent.triggered, [("exited", {
    "plate": "78라1234", "location": "정문 입주민입차", "time": "2026-12-12T10:03:00+09:00"})])
ent.async_update_callback()
check("same record does not fire twice", (len(ent.triggered), len(bus)), (1, 1))

# After a restart with nothing new: the restored entity fires nothing.
api = car_api([row(5)], stored=5)
asyncio.run(api.fetch_cars())
ent = make_entity(api)
ent.triggered.clear()
bus.clear()
asyncio.run(ent.async_added_to_hass())
check("restart with nothing new: entity added, nothing fired", (ent.triggered, bus), ([], []))

# --- logbook rows ---------------------------------------------------------------------
logbook = _load("logbook")
check("logbook message has plate, place and server time",
      logbook.car_message({"plate": "12가3456", "event_type": "entered",
                           "location": "정문 입주민입차", "time": "2026-12-11T23:22:41+09:00"}),
      "12가3456 entered at 정문 입주민입차 (12-11 23:22)")
check("logbook message without extras", logbook.car_message({"event_type": "exited"}), "Car exited")
_described = {}
logbook.async_describe_events(None, lambda domain, event, fn: _described.update({(domain, event): fn}))
_row = _described[("bestin", "bestin_car")](types.SimpleNamespace(data={
    "device_id": "dev_car", "event_type": "parked", "time": "bad"}))
check("logbook row is not tied to the entity", sorted(_row.values()),
      sorted(["BESTIN Parking", "Car parked (bad)", "mdi:car-brake-parking"]))

# --- every platform signal has a name in the hub ----------------------------------------
_hub_src = open(f"{REPO}/hub.py").read()
_map = _hub_src[_hub_src.index("def async_signal_new_device"):]
_map = _map[:_map.index("}")]
_names = {n for n in dir(const) if n.startswith("NEW_")}
check("hub names every platform signal",
      sorted(n for n in _names if f"{n}:" not in _map), [])

print()
print("FAILURES:", failures if failures else "none")
sys.exit(1 if failures else 0)
