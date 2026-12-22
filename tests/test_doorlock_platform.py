"""Offline test: each gateway puts the door lock on the right platform.

RS-485 registers a switch and sends the same packet as upstream commit 34df0cd.
The cloud can't open the door remotely. Cloud 1.0, like the iPark app, shows a
read-only binary_sensor. 2.0 makes it a lock that only locks, and away mode an
alarm panel that only arms away, both sending the app's command. The registry
cleanup must remove only the entries on platforms a gateway no longer uses,
since it runs on every start.

Loads the real const.py, controller.py, center.py, iparkapp.py and __init__.py
with stubbed Home Assistant modules.
"""

import asyncio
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


def checksummed(*head):
    packet = bytearray(head) + b"\x00"
    packet[-1] = _rs485().calculate_checksum(packet)
    return packet


def _rs485(gateway_type="General"):
    ctrl = object.__new__(controller.BestinController)
    ctrl.gateway_type = gateway_type
    ctrl.hub_id = "hub"
    ctrl.devices = {}
    ctrl.entity_groups = {}
    ctrl.timestamp = 0
    ctrl.signals = []
    ctrl.add_device_callback = lambda signal, device: ctrl.signals.append(signal)
    ctrl.queue = asyncio.Queue()
    return ctrl


def status_frame(state_byte):
    # Layout from parse_doorlock: a 10-byte 0x41 frame with the state in byte 5.
    return checksummed(0x02, 0x41, 0x82, 0x00, 0x00, state_byte, 0, 0, 0)


# --- RS-485: a status frame creates a switch --------------------------------
ctrl = _rs485()
ctrl.handle_device_packet(status_frame(0xAE))
device = ctrl.devices["bestin_doorlock_0"]
check("RS-485 door lock is a switch", device.domain, "switch")
check("RS-485 notifies the switch platform", ctrl.signals, [const.NEW_SWITCH])
check("RS-485 unique_id is upstream's", device.unique_id, "bestin_doorlock_0")
check("RS-485 state from a status frame", device.info.state, True)
ctrl.handle_device_packet(status_frame(0x00))
check("RS-485 state clears", device.info.state, False)


# --- RS-485: the switch reaches the wire, as upstream sends it ---------------
async def rs485_commands():
    ctrl = _rs485()
    sent = []

    async def send_data(packet):
        sent.append(packet.hex())

    ctrl.send_data = send_data
    for value in (True, False):
        await ctrl.enqueue_command("bestin_doorlock_0", value)
        await ctrl.send_packet_queue(ctrl.queue.get_nowait())
    return sent


# From running upstream 34df0cd. It ignores the value, so on and off are identical.
check(
    "RS-485 on and off send upstream's packet",
    asyncio.run(rs485_commands()),
    ["0241020001000000004e", "0241020001000000004e"],
)


# --- cloud: read-only state plus a lock button, as in the app --------------
def cloud_api(version):
    # The real constructor, so a new attribute in __init__ can't break this test.
    signals = []
    entry = types.SimpleNamespace(data={const.CONF_SESSION: {}}, options={})
    api = center.BestinCenterAPI(
        types.SimpleNamespace(), entry, {}, "hub", version,
        lambda signal, device: signals.append(signal),
    )
    api.signals = signals
    api.requests = []

    async def request_feature_command(device_type, room_id, unit, value):
        api.requests.append((device_type, room_id, unit, value))

    api.request_feature_command = request_feature_command
    return api


api = cloud_api(const.SMART_HOME_1)
api._parse_common_status("doorlock", 1, "1", "on")
check("cloud 1.0 door lock is a binary_sensor", next(iter(api.devices.values())).domain, "binary_sensor")
check("cloud 1.0 notifies the binary_sensor platform", api.signals, [const.NEW_BINARY_SENSOR])

api = cloud_api(const.SMART_HOME_2)
api._parse_common_status("doorlock", 1, "1", "on")
check("2.0 door lock is a lock", api.devices["bestin_doorlock_1_1"].domain, "lock")
check("2.0 notifies the lock platform", api.signals, [const.NEW_LOCK])
check("2.0 door lock keeps its unique_id", api.devices["bestin_doorlock_1_1"].unique_id, "bestin_doorlock_1_1")
check("2.0 door lock sits on the hub device", "doorlock" in const.HUB_DEVICE_TYPES, True)


# --- 2.0 away mode: one alarm panel with the server's state -----------------
api.set_device("mode", 1, None, "normal")
check("2.0 away mode is an alarm panel", api.devices["bestin_mode_1"].domain, "alarm_control_panel")
check("2.0 away mode keeps the server's state", api.devices["bestin_mode_1"].info.state, "normal")
check("2.0 away mode keeps its unique_id", api.devices["bestin_mode_1"].unique_id, "bestin_mode_1")
check("no buttons for the lock or away mode", {d.domain for d in api.devices.values()}, {"lock", "alarm_control_panel"})


class _Errors(logging.Handler):
    """Records ERROR lines, so a command that fails inside its try/except
    can't pass just because the right request went out first."""

    def __init__(self):
        super().__init__(logging.ERROR)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


def no_errors(run):
    errors = _Errors()
    center.LOGGER.addHandler(errors)
    try:
        result = run()
    finally:
        center.LOGGER.removeHandler(errors)
    return result, errors.lines


class _Put:
    def __init__(self, sent):
        self.sent = sent

    def put(self, url, headers=None, json=None):
        self.sent.append((url, json))

        class _R:
            status = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def json(self, content_type=None):
                return {"result": "ok"}

        return _R()


async def away(start_state):
    sent = []
    api = cloud_api(const.SMART_HOME_2)
    api.entry = types.SimpleNamespace(data={const.CONF_SESSION: {center.CONF_URL: "https://x"}})
    api.session = _Put(sent)
    api._v2_headers = lambda: {}
    reads = iter([start_state, "unoccupied"])

    async def fetch(feature, room, unit=None):
        api.mode_units[room] = "null"
        api.mode_states[room] = next(reads)

    api.mode_units, api.mode_states = {}, {}
    api.fetch_feature_status = fetch
    real_sleep = center.asyncio.sleep
    center.asyncio.sleep = lambda s: real_sleep(0)
    try:
        await api.set_away_mode(1)
    finally:
        center.asyncio.sleep = real_sleep
    return sent


check("set away mode sends the app's command when off", no_errors(lambda: asyncio.run(away("normal"))),
      ([("https://x/v2/api/features/mode/1/apply", {"unit": "null", "state": "unoccupied"})], []))
check("set away mode sends nothing when already set", no_errors(lambda: asyncio.run(away("unoccupied"))), ([], []))

locks = []


async def lock_doorlock(room_id):
    locks.append(room_id)


armed = []


async def set_away_mode(room_id):
    armed.append(room_id)


api.lock_doorlock = lock_doorlock
api.set_away_mode = set_away_mode
asyncio.run(api.enqueue_command("bestin_doorlock_1_1", None, lock=True))
check("lock routes to the app's lock", locks, [1])
asyncio.run(api.enqueue_command("bestin_doorlock_1_1", None, switch="on"))
check("anything else sends nothing to the lock", (locks, api.requests), ([1], []))
asyncio.run(api.enqueue_command("bestin_mode_1", None, arm="away"))
check("arm away routes to the app's away mode", armed, [1])
asyncio.run(api.enqueue_command("bestin_mode_1", None, arm="disarm"))
check("anything else sends nothing to away mode", (armed, api.requests), ([1], []))

api = cloud_api(const.SMART_HOME_1)
asyncio.run(api.enqueue_command("bestin_doorlock_1_1", None, switch="on"))
check("cloud v1 sends nothing, as upstream", api.requests, [])


# --- cloud: the lock command matches the app --------------------------------
class _Resp:
    status = 200

    def __init__(self, body):
        self.body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def json(self, content_type=None):
        return self.body


def lock_run(states):
    """states: what each status read returns, in order."""
    api = cloud_api(const.SMART_HOME_2)
    api.entry = types.SimpleNamespace(data={const.CONF_SESSION: {center.CONF_URL: "https://x"}})
    api._v2_headers = lambda: {}
    puts = []
    reads = iter(states)

    async def fetch_feature_status(name, room_id, unit=None):
        api.doorlock_units[room_id] = "1"
        api.doorlock_states[room_id] = next(reads)

    api.doorlock_units, api.doorlock_states = {}, {}
    api.fetch_feature_status = fetch_feature_status
    api.session = types.SimpleNamespace(
        put=lambda url, headers, json: (puts.append((url, json)), _Resp({"result": "ok"}))[1]
    )
    real_sleep = center.asyncio.sleep

    async def no_sleep(_):
        return None

    center.asyncio.sleep = no_sleep
    try:
        asyncio.run(center.BestinCenterAPI.lock_doorlock(api, 1))
    finally:
        center.asyncio.sleep = real_sleep
    return puts


APP_PUT = ("https://x/v2/api/features/doorlock/1/apply", {"unit": "1", "state": "close"})
check("already locked: nothing sent (the app only alerts)", no_errors(lambda: lock_run(["close"])), ([], []))
check("open: sends the app's close, stops once locked", no_errors(lambda: lock_run(["open", "close"])), ([APP_PUT], []))
check("gives up after 5 tries, as the app", no_errors(lambda: lock_run(["open"] * 6)), ([APP_PUT] * 5, []))


# --- iPark app: stays read-only ---------------------------------------------
app = object.__new__(iparkapp.BestinIparkAppAPI)
app.hub_id = "hub"
app.devices = {}
app.entity_groups = {}
app.signals = []
app.add_device_callback = lambda signal, device: app.signals.append(signal)
app._set_device("doorlock", 1, "1", True)
device = next(iter(app.devices.values()))
check("iPark door lock stays a binary_sensor", device.domain, "binary_sensor")
check("iPark notifies the binary_sensor platform", app.signals, [const.NEW_BINARY_SENSOR])
check("iPark unique_id is unchanged", device.unique_id, "bestin_doorlock_1_1")
check(
    "only the iPark door lock differs from the shared map",
    {k for k, v in const.IPARKAPP_PLATFORM_MAP.items() if const.DEVICE_PLATFORM_MAP[k] != v},
    {"doorlock"},
)
check("cloud and iPark show the door lock the same way", const.CENTER_PLATFORM_MAP["doorlock"], const.IPARKAPP_PLATFORM_MAP["doorlock"])


# --- registry cleanup -------------------------------------------------------
def cleanup(data):
    global _registry
    _registry = _Registry(
        [
            ("switch.bestin_door_lock", "e", "bestin_doorlock_1_1"),
            ("binary_sensor.bestin_door_lock", "e", "bestin_doorlock_1_1"),
            ("binary_sensor.bestin_away_mode", "e", "bestin_mode_1"),
            ("button.bestin_lock_door", "e", "bestin_doorlock_1_lock-ABC"),
            ("button.bestin_set_away_mode", "e", "bestin_mode_1_away-ABC"),
            ("lock.bestin_door_lock", "e", "bestin_doorlock_1_1"),
            ("alarm_control_panel.bestin_away_mode", "e", "bestin_mode_1"),
            ("switch.bestin_gas", "e", "bestin_gas_1"),
            ("binary_sensor.other_door_lock", "other", "bestin_doorlock_1_1"),
        ]
    )
    integration._cleanup_stale_doorlock_entities(None, types.SimpleNamespace(entry_id="e", data=data))
    return set(_registry.entities)


UNRELATED = {
    "binary_sensor.bestin_away_mode",
    "button.bestin_set_away_mode",
    "switch.bestin_gas",
    "binary_sensor.other_door_lock",
}
# 1.0, iPark and RS-485 never make these; the cleanup leaves them alone.
V2_ONLY = {
    "button.bestin_lock_door",
    "lock.bestin_door_lock",
    "alarm_control_panel.bestin_away_mode",
}
check(
    "RS-485 keeps the switch, drops the old binary_sensor",
    cleanup({"host": "1.2.3.4", "port": 8899}),
    UNRELATED | V2_ONLY | {"switch.bestin_door_lock"},
)
check(
    "cloud 1.0 keeps the binary_sensor, drops the old switch",
    cleanup({const.CONF_SESSION: {}, "username": "u"}),
    UNRELATED | V2_ONLY | {"binary_sensor.bestin_door_lock"},
)
check(
    "iPark keeps the binary_sensor, drops the old switch",
    cleanup({sys.modules["bst.iparkapp_const"].CONF_IPARKAPP_SITE: "x"}),
    UNRELATED | V2_ONLY | {"binary_sensor.bestin_door_lock"},
)
check(
    "2.0 keeps the lock and alarm panel, drops the old sensors, switch and buttons",
    cleanup({const.CONF_SESSION: {}}),
    {"lock.bestin_door_lock", "alarm_control_panel.bestin_away_mode",
     "switch.bestin_gas", "binary_sensor.other_door_lock"},
)


# --- elevator cleanup: old switches, floor/direction, extra down calls -------
def elevator_cleanup(data):
    global _registry
    _registry = _Registry(
        [
            ("switch.bestin_elevator_down", "e", "bestin_elevator_1_1"),
            ("switch.bestin_elevator_up", "e", "bestin_elevator_1_up"),
            ("button.bestin_elevator_down", "e", "bestin_elevator_1_1"),
            ("button.bestin_elevator_up", "e", "bestin_elevator_1_up"),
            ("button.bestin_elevator_down_2", "e", "bestin_elevator_1_2"),
            ("sensor.bestin_elevator_floor_1", "e", "bestin_elevator_1_floor_1"),
            ("sensor.bestin_elevator_direction_1", "e", "bestin_elevator_1_direction_1"),
            ("switch.bestin_gas", "e", "bestin_gas_1"),
            ("sensor.other_floor", "other", "bestin_elevator_1_floor_1"),
        ]
    )
    integration._cleanup_elevator_entities(None, types.SimpleNamespace(entry_id="e", data=data))
    return set(_registry.entities)


check(
    "cloud keeps only the down and up buttons",
    elevator_cleanup({const.CONF_SESSION: {}}),
    {"button.bestin_elevator_down", "button.bestin_elevator_up",
     "switch.bestin_gas", "sensor.other_floor"},
)
check(
    "RS-485 entries are left alone",
    len(elevator_cleanup({"host": "1.2.3.4", "port": 8899})),
    9,
)

print()
print("FAILURES:", failures if failures else "none")
sys.exit(1 if failures else 0)
