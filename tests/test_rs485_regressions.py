"""Offline test: RS-485 regressions against upstream v1.1.9 behaviour.

There is no RS-485 hardware to test on, so upstream's output is the reference.
Runs real packets from guide/packet_dump.txt through the real controller.py and
sensor.py. The expected numbers below are what upstream commit 34df0cd produces
for the same packets. Also runs the real async_setup_entry for a new RS-485
install, the real thermostat step for each gateway, and checks the iPark app
keys that v1.4.10 fixed stay fixed.
"""

import asyncio
import enum
import importlib.util
import os
import re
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

    def __or__(self, other):
        # Flags such as ClimateEntityFeature.A | B.
        return _Placeholder(f"{self}|{other}")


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
    def __init__(self, *args, **kwargs):
        pass


class _BestinDevice:
    def __init__(self, device, hub):
        self._device_info = device.info
        self.hub = hub


class _ColorMode(str, enum.Enum):
    BRIGHTNESS = "brightness"
    COLOR_TEMP = "color_temp"


for name in (
    "homeassistant",
    "homeassistant.components",
    "homeassistant.components.fan",
    "homeassistant.config_entries",
    "homeassistant.helpers",
    "homeassistant.helpers.dispatcher",
    "homeassistant.helpers.entity_platform",
    "homeassistant.helpers.event",
    "homeassistant.helpers.restore_state",
    "homeassistant.exceptions",
    "serial_asyncio_fast",
):
    _module(name)
_module(
    "homeassistant.components.climate",
    DOMAIN="climate",
    ClimateEntity=_Entity,
)
_module(
    "homeassistant.components.climate.const",
    SERVICE_SET_TEMPERATURE="set_temperature",
    ATTR_HVAC_MODE="hvac_mode",
    ATTR_PRESET_MODE="preset_mode",
    ATTR_PRESET_MODES="preset_modes",
    ATTR_CURRENT_TEMPERATURE="current_temperature",
    ATTR_HVAC_ACTION="hvac_action",
    HVACAction=types.SimpleNamespace(HEATING="heating", IDLE="idle", OFF="off",
                                     COOLING="cooling", DRYING="drying", FAN="fan"),
    HVACMode=types.SimpleNamespace(HEAT="heat", OFF="off", COOL="cool", DRY="dry",
                                   FAN_ONLY="fan_only", AUTO="auto"),
)
_module("homeassistant.components.light", ColorMode=_ColorMode)
_module(
    "homeassistant.components.sensor",
    SensorEntity=_Entity,
)
_module(
    "homeassistant.const",
    Platform=_Platform,
    ATTR_STATE="state",
    WIND_SPEED="wind_speed",
    CONF_PORT="port",
    CONF_USERNAME="username",
    EVENT_HOMEASSISTANT_STOP="stop",
)
_module("homeassistant.core", callback=lambda f: f, HomeAssistant=object, State=object, Event=object)
sys.modules["homeassistant.helpers.restore_state"].RestoreEntity = type("RestoreEntity", (), {})


class _DeviceRegistry:
    def __init__(self):
        self.models = []

    def async_get_or_create(self, **kwargs):
        self.models.append(kwargs["model"])
        return types.SimpleNamespace(id="hub-device")

    def async_get_device_by_identifier(self, identifier, entry_id):
        return None


_device_registry = _DeviceRegistry()
_entity_registry = types.SimpleNamespace(entities={})
_dr = _module("homeassistant.helpers.device_registry", async_get=lambda hass: _device_registry,
              async_entries_for_config_entry=lambda reg, entry_id: [])
_er = _module("homeassistant.helpers.entity_registry", async_get=lambda hass: _entity_registry)
sys.modules["homeassistant.helpers"].device_registry = _dr
sys.modules["homeassistant.helpers"].entity_registry = _er

pkg = types.ModuleType("bst")
pkg.__path__ = [REPO]
sys.modules["bst"] = pkg
_module("bst.device", BestinDevice=_BestinDevice)
_module("bst.center", BestinCenterAPI=object)
_module("bst.iparkapp", BestinIparkAppAPI=object)
_module("bst.notify")


def _load(name, alias=None):
    alias = alias or f"bst.{name}"
    spec = importlib.util.spec_from_file_location(
        alias, f"{REPO}/{name}.py", submodule_search_locations=None
    )
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = "bst"
    sys.modules[alias] = mod
    spec.loader.exec_module(mod)
    return mod


const = _load("const")
iparkapp_const = _load("iparkapp_const")
_load("errors")
_load("until")
controller = _load("controller")


def new_ctrl():
    """A bare controller (no __init__) with the duty-cycle state it needs."""
    ctrl = object.__new__(controller.BestinController)
    ctrl.hass = None
    ctrl.queue = controller.AsyncQueue()
    ctrl.room_sensors = {}
    ctrl._room_sensor_unsub = {}
    ctrl._seeded_rooms = set()
    ctrl._room_last = {}
    ctrl._room_fed = {}
    ctrl._room_raw = {}
    ctrl.duty_cycle = controller.DutyCycleController(
        send_command=ctrl._send_duty_pulse,
        on_state_change=ctrl._duty_cycle_changed,
        acked=True,
    )
    return ctrl
hub_module = _load("hub")
sensor = _load("sensor")
climate = _load("climate")
integration = _load("__init__", "bst.integration")

failures = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        failures.append(name)


def dump_packets():
    with open(os.path.join(ROOT, "guide", "packet_dump.txt"), encoding="utf-8") as f:
        for line in f:
            digits = re.sub(r"[^0-9a-fA-F]", "", line)
            if digits and len(digits) % 2 == 0:
                yield bytearray.fromhex(digits)


def rs485_sensors(gateway_type):
    ctrl = new_ctrl()
    ctrl.gateway_type = gateway_type
    ctrl.hub_id = "hub"
    ctrl.devices = {}
    ctrl.entity_groups = {}
    ctrl.timestamp = 0
    ctrl.add_device_callback = lambda signal, device: None
    for packet in dump_packets():
        ctrl.handle_device_packet(packet)
    hub = types.SimpleNamespace(wp_version=f"{gateway_type}-generation")
    return {
        device.info.device_id: sensor.BestinSensor(device, hub)
        for device in ctrl.devices.values()
        if device.domain == "sensor"
    }


KWH = sensor.UnitOfEnergy.KILO_WATT_HOUR
M3 = sensor.UnitOfVolume.CUBIC_METERS
M3H = sensor.UnitOfVolumeFlowRate.CUBIC_METERS_PER_HOUR
WATT = sensor.UnitOfPower.WATT
CLS = sensor.SensorDeviceClass

# (value, unit, device class, state class), all as upstream 34df0cd reports them.
UPSTREAM = {
    "General": {
        "electric_total": (36151.6, KWH, CLS.ENERGY, "total_increasing"),
        "electric_realtime": (1222, WATT, CLS.POWER, "measurement"),
        "gas_total": (511.19, M3, CLS.GAS, "total_increasing"),
        "gas_realtime": (0.0, M3H, None, "measurement"),
        "heat_total": (36.61, M3, None, "total_increasing"),
        "heat_realtime": (0.0, M3H, None, "measurement"),
        "hotwater_total": (1004.24, M3, None, "total_increasing"),
        "hotwater_realtime": (0.0, M3H, None, "measurement"),
        "water_total": (1480.53, M3, CLS.WATER, "total_increasing"),
        "water_realtime": (0.0, M3H, None, "measurement"),
    },
    "AIO": {
        "electric_total": (36151.6, KWH, CLS.ENERGY, "total_increasing"),
        "electric_realtime": (1222, WATT, CLS.POWER, "measurement"),
        "gas_total": (423.6, M3, CLS.GAS, "total_increasing"),
        "gas_realtime": (0.0, M3H, None, "measurement"),
        "water_total": (480.53, M3, CLS.WATER, "total_increasing"),
        "water_realtime": (0.0, M3H, None, "measurement"),
    },
}

for gateway, want in UPSTREAM.items():
    sensors = rs485_sensors(gateway)
    for meter, expected in want.items():
        entity = sensors[f"bestin_energy_{meter}"]
        check(
            f"{gateway} {meter}",
            (
                entity.native_value,
                entity.native_unit_of_measurement,
                entity.device_class,
                entity.state_class,
            ),
            expected,
        )

# v1.4.10 fixed these. Rebuilding their key from the device_id would give
# "1:mine:elec", so make sure the RS-485 fix did not undo that.
for device_type, device_id, unit, state_class in (
    ("energy:mineelec", "bestin_energy_1_mine_elec", KWH, "total_increasing"),
    ("energy:avggas", "bestin_energy_1_avg_gas", M3, "total"),
):
    info = types.SimpleNamespace(device_type=device_type, device_id=device_id, state=1.5)
    entity = sensor.BestinSensor(types.SimpleNamespace(info=info), None)
    check(
        f"iPark app {device_type} keeps its v1.4.10 fix",
        (entity.native_value, entity.native_unit_of_measurement, entity.state_class),
        (1.5, unit, state_class),
    )

# Thermostat step: only the iPark app server rounds to whole degrees.
for label, data, has_version, want in (
    ("iPark app", {iparkapp_const.CONF_IPARKAPP_SITE: "x"}, True, 1.0),
    ("cloud v1", {"username": "x"}, True, 0.5),
    ("cloud v2", {"session": {}}, True, 0.5),
    ("RS-485", {"port": 8899}, False, 0.5),
):
    hub = object.__new__(hub_module.BestinHub)
    hub.entry = types.SimpleNamespace(data=data)
    entity = object.__new__(climate.BestinClimate)
    entity.hub = hub
    entity._version_exists = has_version
    entity._device_info = types.SimpleNamespace(state={})
    check(f"thermostat step on {label}", entity.target_temperature_step, want)

# A duty-cycle room on a preset takes half degrees (judged on the room
# sensor); on 'none' it keeps the wallpad's whole degrees.
for preset, want in (("duty_cycle", 0.5), ("away", 0.5), ("none", 1.0)):
    hub = object.__new__(hub_module.BestinHub)
    hub.entry = types.SimpleNamespace(data={iparkapp_const.CONF_IPARKAPP_SITE: "x"})
    entity = object.__new__(climate.BestinClimate)
    entity.hub = hub
    entity._version_exists = True
    entity._device_info = types.SimpleNamespace(state={
        "preset_modes": ["none", "duty_cycle", "away", "frost"],
        "preset_mode": preset,
    })
    check(f"iPark app step on preset {preset}", entity.target_temperature_step, want)


# A new RS-485 install has no saved gateway mode. Setup must finish.
class _Entries:
    async def async_forward_entry_setups(self, entry, platforms):
        self.forwarded = True


async def new_install():
    entry = types.SimpleNamespace(
        entry_id="e",
        unique_id="1.2.3.4",
        data={"host": "1.2.3.4", "port": 8899},
        options={},
        async_on_unload=lambda *a: None,
        add_update_listener=lambda *a: None,
    )
    hass = types.SimpleNamespace(
        data={},
        config_entries=_Entries(),
        bus=types.SimpleNamespace(async_listen_once=lambda *a: None),
    )

    async def connect(self):
        return True

    async def initialize(self):
        # What determine_gateway_mode leaves behind, without a serial bus.
        self.gateway_mode = ("General", None)

    hub_module.BestinHub.connect = connect
    hub_module.BestinHub.async_initialize_serial = initialize
    await integration.async_setup_entry(hass, entry)
    return hass


try:
    hass = asyncio.run(new_install())
    check("new RS-485 install finishes setup", hass.config_entries.forwarded, True)
    check("hub device gets the detected mode", _device_registry.models, ["General-generation"])
except Exception as ex:  # noqa: BLE001
    check("new RS-485 install finishes setup", repr(ex), None)

# Fixes found in laz-'s fork (github.com/laz-/ha-bestin).
CM = hub_module.ConnectionManager


class _Writer:
    def __init__(self):
        self.closed = False

    def is_closing(self):
        return self.closed

    def close(self):
        self.closed = True

    async def wait_closed(self):
        pass


def _socket_cm(data=b"", eof=False):
    cm = CM("10.0.0.1:8899")
    cm.reader = asyncio.StreamReader()
    if data:
        cm.reader.feed_data(data)
    if eof:
        cm.reader.feed_eof()
    cm.writer = _Writer()
    cm.reconnects = 0

    async def fake_reconnect():
        cm.reconnects += 1
        await cm._close_writer()
        return False

    cm.reconnect = fake_reconnect
    return cm


async def connection_cases():
    # EOF used to return b'' forever with no reconnect.
    cm = _socket_cm(eof=True)
    got = await cm.receive()
    check("EOF reconnects", (got, cm.reconnects, cm.is_connected()), (None, 1, False))

    # A half-open socket used to block forever.
    cm = _socket_cm()
    cm.read_timeout = 0.05
    got = await cm.receive()
    check("silence times out and reconnects", (got, cm.reconnects), (None, 1))

    # A closed socket writer no longer counts as connected.
    cm = _socket_cm()
    cm.writer.closed = True
    check("closed writer is not connected", cm.is_connected(), False)

    # 0x32 (second gas valve) is a fixed 10-byte packet, not 0x80 = 128 bytes.
    gas2 = bytearray([0x02, 0x32, 0x80, 0x05, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00])
    therm = bytearray.fromhex("02281091000101170100f800000000ff")
    cm = _socket_cm(bytes(gas2) + bytes(therm))
    first = await cm.receive()
    second = await cm.receive()
    check("0x32 framed as 10 bytes", (len(first), first[1]), (10, 0x32))
    check("packet after 0x32 not swallowed", (len(second), second[1]), (16, 0x28))

    # 0x41 doorlock: 02 41 00 / 02 41 80 are fixed 10-byte packets (#3's
    # diagnostics showed 02 41 00 dropped as an invalid length), while
    # 02 41 06 01 xx cs is a real 6-byte packet.
    door_q = bytes.fromhex("02410017000000000000")
    door_r = bytes.fromhex("02418017800100000000")
    door_6 = bytes.fromhex("024106017034")
    cm = _socket_cm(door_q + door_r + door_6 + bytes(therm))
    framed = [bytes(await cm.receive()) for _ in range(4)]
    check(
        "0x41 framed as 10, 10, 6 then thermostat",
        [(len(p), p[1]) for p in framed],
        [(10, 0x41), (10, 0x41), (6, 0x41), (16, 0x28)],
    )

    # A foreign protocol (02 21 11 ... from #25) is counted by header so the
    # problem report shows it; the BESTIN packet after it still frames.
    cm = _socket_cm(bytes.fromhex("022111aa02221100") + bytes(therm))
    got = await cm.receive()
    check("foreign frames skipped, thermostat framed", (len(got), got[1]), (16, 0x28))
    check("skipped headers counted", cm.skipped_headers, {"21": 1, "22": 1})

    # Real gas valve packets captured by Kevrik (https://github.com/Kevrik/ha-bestin),
    # including the 02 31 01 / 02 31 81 kind that upstream framed wrongly.
    real_gas = [
        bytes.fromhex(h) for h in (
            "02310009000000000042",
            "02318009800000002062",
            "0231010A000000002062",
            "0231810A800000002062",
        )
    ]
    cm = _socket_cm(b"".join(real_gas) + bytes(therm))
    framed = [await cm.receive() for _ in range(len(real_gas) + 1)]
    check(
        "real gas packets framed one by one",
        [bytes(p) for p in framed[:-1]],
        real_gas,
    )
    check("packet after real gas packets not swallowed", (len(framed[-1]), framed[-1][1]), (16, 0x28))
    check(
        "real gas packets pass checksum",
        [controller.BestinController.verify_checksum(None, p) for p in real_gas],
        [True] * 4,
    )

    # Packet resync (from siisee11, https://github.com/siisee11/ha-bestin).
    # A 0x02 inside data, then a real packet starting one byte later.
    cm = _socket_cm(bytes([0x02, 0x02]) + bytes(therm))
    got = await cm.receive()
    check("stray 0x02 does not lose the next packet", bytes(got), bytes(therm))

    # A stray 0x02 followed by a bad length byte, then a real packet.
    cm = _socket_cm(bytes([0x02, 0x28, 0x01]) + bytes(therm))
    got = await cm.receive()
    check("bad length byte gives no fragment", bytes(got), bytes(therm))

    # 0x17 (AIO) packets used to be dropped by the header check.
    p17 = bytes([0x02, 0x17, 0x80, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])
    cm = _socket_cm(p17 + bytes(therm))
    check("0x17 packet is read", (bytes(await cm.receive()), len(await cm.receive())), (p17, 16))

    # Two tasks fail at once: the second must not close what the first reopened.
    cm = CM("10.0.0.1:8899")
    old = _Writer()
    cm.writer = old
    opened = []

    async def fake_connect(timeout=5):
        await asyncio.sleep(0.01)
        cm.writer = _Writer()
        opened.append(cm.writer)
        return True

    cm.connect = fake_connect
    cm.last_reconnect_attempt = None
    results = await asyncio.gather(cm.reconnect(), cm.reconnect())
    check(
        "concurrent reconnect opens once and keeps it",
        (results, len(opened), cm.writer is opened[0], cm.is_connected()),
        ([True, True], 1, True, True),
    )

    # A refused connection returns False instead of recursing into reconnect().
    cm = CM("10.0.0.1:8899")

    async def refuse():
        raise ConnectionRefusedError("refused")

    cm._connect_socket = refuse
    check("refused connect returns False", await cm.connect(), False)


asyncio.run(connection_cases())

ctrl = new_ctrl()
ctrl.gateway_type = "General"
ctrl.hub_id = "hub"
ctrl.devices = {}
ctrl.entity_groups = {}
ctrl.timestamp = 0
ctrl.add_device_callback = lambda signal, device: None
for header, state in ((0x31, 1), (0x32, 0)):
    packet = bytearray([0x02, header, 0x80, 0x05, 0x00, state, 0x00, 0x00, 0x00, 0x00])
    packet[-1] = ctrl.calculate_checksum(packet)
    ctrl.handle_device_packet(packet)
check(
    "two gas valves become gas_0 and gas_1",
    {d: p.info.state for d, p in ctrl.devices.items() if "gas" in d},
    {"bestin_gas_0": True, "bestin_gas_1": False},
)
check("gas_0 command goes to 0x31", ctrl.make_gas_packet(1, 0, 0, None, False)[1], 0x31)
check("gas_1 command goes to 0x32", ctrl.make_gas_packet(1, 1, 0, None, False)[1], 0x32)

queue_item = {"command_packet": None}
ctrl.validate_response(bytearray(10), queue_item)
check("reply before any command is ignored", "acknowledgment" in queue_item, False)

check("unknown sub-type is skipped", ctrl.initial_device("light_1", "sparkle", 1), None)


async def climate_cases():
    sent = []
    entity = object.__new__(climate.BestinClimate)
    entity._version_exists = False
    entity._hvac_modes = ["off", "heat"]

    async def enqueue_command(**kwargs):
        sent.append(kwargs)

    entity.enqueue_command = enqueue_command
    await entity.async_turn_on()
    await entity.async_turn_off()
    check("thermostat turn on and off send commands", sent, [{"mode": True}, {"mode": False}])


asyncio.run(climate_cases())


async def stop_waits():
    ctrl2 = new_ctrl()
    finished = []

    async def worker():
        try:
            await asyncio.sleep(10)
        finally:
            await asyncio.sleep(0)
            finished.append(True)

    ctrl2.tasks = [asyncio.get_running_loop().create_task(worker())]
    await asyncio.sleep(0)
    await ctrl2.stop()
    check("stop waits for tasks to end", finished, [True])


asyncio.run(stop_waits())


# Fixes found in pjb5592's fork.
class _FanFeature(enum.IntFlag):
    SET_SPEED = 1
    TURN_ON = 2
    TURN_OFF = 4
    PRESET_MODE = 8


sys.modules["homeassistant.components.fan"].FanEntity = _Entity
sys.modules["homeassistant.components.fan"].FanEntityFeature = _FanFeature
sys.modules["homeassistant.components.fan"].ATTR_PRESET_MODE = "preset_mode"
sys.modules["homeassistant.components.fan"].ATTR_PRESET_MODES = "preset_modes"
_module("homeassistant.util")
_module(
    "homeassistant.util.percentage",
    ordered_list_item_to_percentage=lambda items, item: (items.index(item) + 1) * 100 // len(items),
    percentage_to_ordered_list_item=lambda items, pct: items[0],
)
sys.modules["homeassistant.const"].STATE_ON = "on"
sys.modules["homeassistant.const"].STATE_OFF = "off"
fan = _load("fan")

for label, on_off, speed, want in (
    ("stopped (speed 0)", 0x00, 0x00, 0),
    ("speed 1", 0x01, 0x01, 33),
    ("speed 3", 0x01, 0x03, 100),
):
    packet = bytearray(10)
    packet[5], packet[6] = on_off, speed
    _, state = controller.BestinController.parse_fan(None, packet)
    entity = object.__new__(fan.BestinFan)
    entity._device_info = types.SimpleNamespace(state=state)
    entity._speed_list = state["speed_list"]
    check(f"local fan percentage when {label}", entity.percentage, want)

# Gen2 room 1 with two lights: the first dims, the second is on/off only.
packet = bytearray(18 + 13 * 2)
packet[1], packet[10], packet[11] = 0x31, 2, 0
packet[18], packet[19], packet[20] = 0x01, 50, 30
packet[31], packet[32], packet[33] = 0x01, 0, 0
state = controller.BestinController.parse_state_gen2(None, packet)
lights = state[1]["light"]
check(
    "Gen2 light without dimming is kept",
    sorted(k for k in lights if not k.startswith("dcvalue")),
    ["0", "1"],
)
check("Gen2 on/off light state", lights["1"]["state"], True)

# Gen2 room replies from guide/dimming_packet_dump.txt. Their length depends on
# the room (58, 59, 72, 99, 137), records are numbered, and 0x8N is an empty slot.
gen2 = new_ctrl()
gen2.gateway_type = "Gen2"
gen2.hub_id = "hub"
gen2.devices = {}
gen2.entity_groups = {}
gen2.timestamp = 0
gen2.add_device_callback = lambda signal, device: None
with open(os.path.join(ROOT, "guide", "dimming_packet_dump.txt"), encoding="utf-8") as f:
    gen2_lines = [bytearray.fromhex(line) for line in f if line.strip()]
gen2_replies = [p for p in gen2_lines if p[3] == 0x91 and gen2.verify_checksum(p)]
check(
    "every Gen2 room reply is handled",
    sorted({f"{p[1]:02x}/{len(p)}" for p in gen2_replies if gen2.handle_device_packet(p)}),
    ["31/99", "32/58", "33/72", "34/59", "35/59", "3f/137"],
)
check(
    "Gen2 lights are numbered by their record",
    sorted(d for d, p in gen2.devices.items() if p.domain == "light"),
    ["bestin_light_15_0", "bestin_light_15_1", "bestin_light_15_6",
     "bestin_light_1_0", "bestin_light_1_1", "bestin_light_1_2",
     "bestin_light_2_0", "bestin_light_2_4", "bestin_light_3_0",
     "bestin_light_3_4", "bestin_light_4_0", "bestin_light_5_0"],
)
check(
    "Gen2 even room with an empty first outlet",
    {d: p.info.state for d, p in gen2.devices.items() if d.startswith("bestin_outlet_4")},
    {"bestin_outlet_4_1": True, "bestin_outlet_4_standbycut_1": False,
     "bestin_outlet_4_powercons_1": 2.6, "bestin_outlet_4_cutvalue_1": 10.0},
)
# one dump line is several frames run together (163 bytes, bad checksum)
check(
    "Gen2 run-together frames are not read as a room",
    [gen2.handle_device_packet(p) for p in gen2_lines if p[3] == 0x91 and len(p) != p[2]],
    [False],
)
check("Gen2 record 5 is commanded as device 5", gen2.make_light_packet(0, 2, 4, None, True)[7], 5)

# Gen2 light turned on with brightness and color temperature in one call
# (a scene does this). The Gen2 packet carries one value, and a brightness or
# color temperature packet leaves on/off as it is (0xFF): each value goes in
# its own command, after an on command when the light is off.
_light_mod = sys.modules["homeassistant.components.light"]
_light_mod.LightEntity = _Entity
_light_mod.DOMAIN = "light"
_light_mod.ATTR_BRIGHTNESS = "brightness"
_light_mod.ATTR_COLOR_TEMP_KELVIN = "color_temp_kelvin"
light = _load("light")


def gen2_light_turn_on(is_on, **kwargs):
    ctrl_l = new_ctrl()
    ctrl_l.gateway_type = "Gen2"
    ctrl_l.timestamp = 0
    entity = object.__new__(light.BestinLight)
    entity._device_info = types.SimpleNamespace(
        device_id="bestin_light_1_0",
        device_type="light",
        state={"state": is_on, "brightness": 50, "color_temp": 30},
    )
    entity._version_exists = False
    entity._color_temp_levels = list(range(3000, 5701, 300))

    async def enqueue(data=None, **kw):
        await ctrl_l.enqueue_command(entity._device_info.device_id, data, **kw)

    entity.enqueue_command = enqueue
    asyncio.run(entity.async_turn_on(**kwargs))
    return [
        bytes(ctrl_l.make_light_packet(0, q["room_id"], q["pos_id"], q["sub_type"], q["value"])[8:11])
        for q in ctrl_l.queue.queue
    ]


check(
    "Gen2 light on: brightness and color temperature each sent",
    gen2_light_turn_on(True, brightness=255, color_temp_kelvin=3000),
    [bytes([0xFF, 100, 0xFF]), bytes([0xFF, 0xFF, 10])],
)
check(
    "Gen2 light off: turned on first, then each value",
    gen2_light_turn_on(False, brightness=255, color_temp_kelvin=3000),
    [bytes([0x01, 0xFF, 0xFF]), bytes([0xFF, 100, 0xFF]), bytes([0xFF, 0xFF, 10])],
)
check(
    "Gen2 light off: plain turn on is one command",
    gen2_light_turn_on(False),
    [bytes([0x01, 0xFF, 0xFF])],
)


async def missing_maker():
    ctrl3 = new_ctrl()
    queue = {"device_type": "nosuch", "timestamp": 0, "room_id": 0,
             "pos_id": 0, "sub_type": None, "value": True}
    raised = None
    try:
        await ctrl3.send_packet_queue(queue)
    except Exception as ex:
        raised = type(ex).__name__
    check("missing packet maker is skipped without error", (raised, "command_packet" in queue), (None, False))


asyncio.run(missing_maker())


async def unanswered_command():
    """Resends log at debug; the failure line names the room, value and packet."""
    import logging as _logging
    records = []
    handler = _logging.Handler()
    handler.emit = records.append
    logger = controller.LOGGER
    logger.addHandler(handler)
    old_level = logger.level
    logger.setLevel(_logging.DEBUG)
    ctrl4 = new_ctrl()
    ctrl4.make_light_packet = lambda *a: bytes([0x02, 0x31, 0x0D])
    sent = []

    async def send_data(packet):
        sent.append(packet)

    class _Queue:
        async def delete(self, item):
            sent.append("deleted")

    ctrl4.send_data = send_data
    ctrl4.queue = _Queue()
    ctrl4.entry = types.SimpleNamespace(options={"max_send_retry": 2})
    queue = {"device_type": "light", "timestamp": 0, "room_id": 3, "pos_id": 1,
             "sub_type": None, "value": True, "send_retry": 1,
             "command_packet": None, "acknowledgment": None}
    for _ in range(2):
        await ctrl4.handle_packet_queue(queue)
    logger.removeHandler(handler)
    logger.setLevel(old_level)
    sending = [r.levelname for r in records if r.getMessage().startswith("Sending")]
    check("only the first send logs at info", sending, ["INFO", "DEBUG"])
    failed = [r.getMessage() for r in records if "Failed after" in r.getMessage()]
    check("failure line names room, value and packet", failed,
          ["light: Failed after 2 attempts, no ACK (room 3, value True, packet 02310d)"])
    check("failed command leaves the queue", sent[-1], "deleted")

    # a waiting duty pulse hears the outcome: False when the tries run out,
    # True on an ACK
    done = asyncio.get_running_loop().create_future()
    queue2 = dict(queue, send_retry=1, done=done, acknowledgment=None)
    for _ in range(2):
        await ctrl4.handle_packet_queue(queue2)
    check("a waiting sender hears the failure", done.result(), False)
    done = asyncio.get_running_loop().create_future()
    queue3 = dict(queue, send_retry=1, done=done, acknowledgment=b"\x02")
    await ctrl4.handle_packet_queue(queue3)
    check("a waiting sender hears the ACK", done.result(), True)


asyncio.run(unanswered_command())

# Thermostat heating or idle (status bits from Camblin, https://github.com/Camblin/ha-bestin).
# Byte 6: 0x01 on, 0x10 heating now. The real dump packet has 0x02 (off).
def therm_action(byte6):
    pkt = bytearray.fromhex("02281091750202190109002173008019")
    pkt[6] = byte6
    room, state = controller.BestinController.parse_thermostat(None, pkt)
    return state["hvac_mode"], state["hvac_action"]

check("thermostat off from real packet", therm_action(0x02), ("off", "off"))
check("thermostat on and heating", therm_action(0x11), ("heat", "heating"))
check("thermostat on and idle", therm_action(0x01), ("heat", "idle"))
check("heating bit ignored when off", therm_action(0x12), ("off", "off"))

ent = object.__new__(climate.BestinClimate)
ent._device_info = types.SimpleNamespace(state={"hvac_mode": "heat"})
check("no hvac_action on gateways that do not report it", ent.hvac_action, None)
ent._device_info.state["hvac_action"] = "heating"
check("hvac_action read from state", ent.hvac_action, "heating")

# The diagnostics snapshot reads the queue length (it used asyncio.Queue.qsize(); the queue is now a deque).
ctrl_q = new_ctrl()
ctrl_q.queue = controller.AsyncQueue()
ctrl_q.gateway_type = "General"
ctrl_q.room_to_command = {}
ctrl_q.connection = types.SimpleNamespace(is_connected=lambda: True, reconnect_attempts=0)
ctrl_q.packets_total = 0
ctrl_q.packet_types = {}
ctrl_q.recent_packets = []
check("diagnostics snapshot reports an empty queue", ctrl_q.diagnostics_snapshot()["queue_size"], 0)
asyncio.run(ctrl_q.queue.put({"n": 1}))
check("diagnostics snapshot counts a queued command", ctrl_q.diagnostics_snapshot()["queue_size"], 1)

# 0xA1 answers the wallpad's once-a-second 0x21 poll with every room in one packet (clock + 4 bytes per room).
# Real frame from a 5-room wallpad (the clock reads 09:35). It repeats the per-room 0x91 data, so it only goes to diagnostics.
ctrl_s = new_ctrl()
ctrl_s.gateway_type = "General"
ctrl_s.devices = {}
a1 = bytearray.fromhex("02281da1" "15" "092305" "1118" "00ea" "0156" "00e9" "0214" "00e9" "0156" "00e9" "0114" "00e7" "5f")
check("0xA1 summary is handled", ctrl_s.handle_device_packet(a1), True)
check("0xA1 summary creates no devices", ctrl_s.devices, {})
check("0xA1 clock", ctrl_s.heating_summary["time"], "09:35")
check("0xA1 rooms: heating bit, setpoint with half degree, current temperature",
      [(r["mode"], r["heating"], r["setpoint"], r["current"]) for r in ctrl_s.heating_summary["rooms"]],
      [(1, True, 24.0, 23.4), (1, False, 22.5, 23.3), (2, False, 20.0, 23.3), (1, False, 22.5, 23.3), (1, False, 20.0, 23.1)])
bad = bytearray(a1); bad[7] = 4
check("0xA1 whose room count does not match its length is ignored", ctrl_s.parse_heating_summary(bad), None)
bad = bytearray(a1); bad[5] = 24
check("0xA1 with an hour of 24 is ignored", ctrl_s.parse_heating_summary(bad), None)
# 0xA2 answers the wallpad's 0x22 (which carried the clock 10:02) with the same layout as 0xA1. Real frames.
a2 = bytearray.fromhex("02281da2" "5b" "0a0205" "1118" "00ed" "0156" "00ea" "0214" "00eb" "0156" "00ec" "0114" "00e9" "03")
check("0xA2 reply is handled and read like 0xA1", (ctrl_s.handle_device_packet(a2), ctrl_s.heating_summary["time"]), (True, "10:02"))
check("the wallpad's 0x22 and 0x42 requests count as understood",
      [ctrl_s.handle_device_packet(bytearray.fromhex(f)) for f in ("02280d22" "5b010a0200000000" "6e", "02280b42" "70010200000" "0" "1b")], [True, True])
# The wallpad's own poll requests are understood (nothing to read); an unknown command still counts as not handled.
for name, frame in (("heating status poll", "02280611" "00" "00"), ("all-room poll", "02280621" "15" "06"),
                    ("device-info poll", "02280601" "12" "00"), ("energy poll", "02d10702" "58" "00" "91"),
                    ("gas poll", "0231000000000000" "0000")):
    check(f"{name} is understood", ctrl_s.handle_device_packet(bytearray.fromhex(frame)), True)
check("an unknown command is still not handled", ctrl_s.handle_device_packet(bytearray.fromhex("02281042" + "00" * 12)), False)
# 0x81 is the heating controller's device info (reply to the wallpad's 0x01 request, every 5 minutes):
# a fixed spec sheet, not a measurement. Real frame from a wallpad with 5 rooms. It must be stored, must NOT
# be parsed as a 0x91 thermostat status (it once showed up as a 132 C thermostat), and must reach climate limits.
info_pkt = bytearray.fromhex("022812811205" "1d03" "0528" "100e0416" "0101" "06" "9d")
ctrl_i = new_ctrl()
ctrl_i.gateway_type = "General"
ctrl_i.hub_id = "hub"
ctrl_i.devices = {}
ctrl_i.entity_groups = {}
ctrl_i.timestamp = 0
ctrl_i.heating_info = None
ctrl_i.add_device_callback = lambda signal, device: None
check("0x81 device info is handled", ctrl_i.handle_device_packet(info_pkt), True)
check("0x81 creates no devices at all", ctrl_i.devices, {})
hi = ctrl_i.heating_info
check("device info rooms", hi["rooms"], 5)
check("device info temperature limits", (hi["min_temp"], hi["max_temp"]), (5, 40))
check("device info flags 0x1d: half degree, sleep, reservation, pause, no outing",
      (hi["half_degree_step"], hi["outing"], hi["sleep"], hi["reservation"], hi["pause"]),
      (True, False, True, True, True))
check("device info flags 0x03: ai and outside temperature, no boiler, no leak",
      (hi["ai"], hi["outside_temperature"], hi["boiler"], hi["leak"]), (True, True, False, False))
check("device info vendor and firmware date", (hi["vendor"], hi["firmware_date"]), (16, "2014-04-22"))
check("device info firmware build and protocol version", (hi["firmware_build"], hi["protocol_version"]), (1, "1.6"))
bad = bytearray(info_pkt); bad[5] = 0
check("device info with 0 rooms is rejected", ctrl_i.parse_heating_info(bad), None)
bad = bytearray(info_pkt); bad[9] = 4
check("device info with a min temperature below 5 is rejected", ctrl_i.parse_heating_info(bad), None)
check("device info of the wrong length is rejected", ctrl_i.parse_heating_info(info_pkt[:-1]), None)

ent_i = object.__new__(climate.BestinClimate)
ent_i.hub = types.SimpleNamespace(api=types.SimpleNamespace(heating_info=None))
check("climate keeps 5-40 until the controller reported its limits", (ent_i.min_temp, ent_i.max_temp), (5, 40))
ent_i.hub.api.heating_info = {"min_temp": 8, "max_temp": 35}
check("climate uses the controller's own limits", (ent_i.min_temp, ent_i.max_temp), (8, 35))
ent_i.hub = types.SimpleNamespace(api=types.SimpleNamespace())
check("climate keeps 5-40 on gateways without device info", (ent_i.min_temp, ent_i.max_temp), (5, 40))
# Standby-power cut-off units answer on the energy bus: 02 <41|42|43> 08 91 <seq> <circuits> <status> <checksum>.
# Real replies from a wallpad with three units (status 0x16 each). Unit 0x43 used to be dropped by the framer.
import ast
_hub_tree = ast.parse(open(os.path.join(REPO, "hub.py"), encoding="utf-8").read())
_fn = next(f for c in _hub_tree.body if isinstance(c, ast.ClassDef) and c.name == "ConnectionManager"
           for f in c.body if isinstance(f, ast.FunctionDef) and f.name == "_is_supported_packet_header")
_fn.decorator_list = []
_ns = {}
exec(compile(ast.Module([_fn], []), "hub.py", "exec"), _ns)
check("framer accepts the three cut-off unit headers",
      [_ns["_is_supported_packet_header"](h) for h in (0x41, 0x42, 0x43)], [True, True, True])
check("framer still rejects an unknown header", _ns["_is_supported_packet_header"](0x44), False)

ctrl_c = new_ctrl()
ctrl_c.gateway_type = "General"
ctrl_c.hub_id = "hub"
ctrl_c.devices = {}
ctrl_c.entity_groups = {}
ctrl_c.timestamp = 0
ctrl_c.add_device_callback = lambda signal, device: None
for frame in ("02410891" "6b0116a2", "02420891" "6f0116a1", "02430891" "730116c0"):
    check("cut-off reply is handled", ctrl_c.handle_device_packet(bytearray.fromhex(frame)), True)
got = {d.info.device_type: set() for d in ctrl_c.devices.values()}
check("cut-off units become four binary sensors each", sorted(got),
      ["cutoff:cut", "cutoff:cutvalue", "cutoff:mode", "cutoff:overload"])
check("three units x four sensors", len(ctrl_c.devices), 12)
unit1 = {k.split("_", 3)[3]: d.info.state for k, d in ctrl_c.devices.items() if k.startswith("bestin_cutoff_1_")}
check("status 0x16 reads as mode off, not cut, value status on, no overload",
      unit1, {"mode_1": False, "cut_1": False, "cutvalue_1": True, "overload_1": False})
ctrl_c.handle_device_packet(bytearray.fromhex("02410891" "6b01" "5a" "00"))   # 0x5a = overload + cut off + mode on
unit1 = {k.split("_", 3)[3]: d.info.state for k, d in ctrl_c.devices.items() if k.startswith("bestin_cutoff_1_")}
check("overload and cut-off bits are read", (unit1["overload_1"], unit1["cut_1"], unit1["mode_1"]), (True, True, False))
check("a status byte outside the valid set is ignored", ctrl_c.parse_cutoff(bytearray.fromhex("02410891" "6b01" "00" "00")), None)
check("a frame whose length does not match its circuit count is ignored",
      ctrl_c.parse_cutoff(bytearray.fromhex("02410891" "6b02" "16" "00")), None)

# Three circuits make the reply 10 bytes long, the same as a door lock packet. It must not create a door lock.
for header in (0x41, 0x42, 0x43):
    ctrl_c.devices = {}
    ctrl_c.entity_groups = {}
    frame3 = bytearray([0x02, header, 0x0A, 0x91, 0x6B, 0x03, 0x16, 0x16, 0x5A, 0x00])
    check(f"three-circuit reply from {header:#x} is handled", ctrl_c.handle_device_packet(frame3), True)
    check("three circuits x four sensors, no door lock",
          (len(ctrl_c.devices), any("doorlock" in k for k in ctrl_c.devices)), (12, False))
ctrl_c.devices = {}
ctrl_c.entity_groups = {}
ctrl_c.handle_device_packet(bytearray.fromhex("0241800001" "0000000000"))
check("a real door lock packet still makes a door lock", [k for k in ctrl_c.devices if "doorlock" in k] != [], True)

# Cold water total is a 4-byte BCD field like the other meters (#3). Packets
# from #3's diagnostics and from upstream's capture used above.
ctrl_e = new_ctrl()
ctrl_e.gateway_type = "General"
for hexpkt, want in (
    ("02d1308269800501060286200001960201695200000000030061300000000004001124000000000500055990000000" "29",
     {"electric": 6028620.0, "water": 1695200.0, "hotwater": 613000.0, "gas": 112400.0, "heat": 55990.0}),
    ("02d130828780050103615160001283020148052900000003010042360000000400511188000000050003661400000059",
     {"electric": 3615160.0, "water": 1480529.0, "hotwater": 1004236.0, "gas": 511188.0, "heat": 36614.0}),
):
    got = ctrl_e.parse_energy(bytearray.fromhex(hexpkt))
    check("energy totals read 4 bytes each", {k: v["total"] for k, v in got.items()}, want)

# The wallpad occasionally sends the outside temperature (0x42, here 2 C) and the heating controller answers
# 0xC2 with the temperature and the AI mode. Real reply from the wallpad: 02 28 0a c2 70 | 02 01 32 23 | 88.
ctrl_o = new_ctrl()
ctrl_o.gateway_type = "General"
ctrl_o.hub_id = "hub"
ctrl_o.devices = {}
ctrl_o.entity_groups = {}
ctrl_o.timestamp = 0
ctrl_o.add_device_callback = lambda signal, device: None
real_c2 = bytearray.fromhex("02280ac27002013223" "88")
check("0xC2 reply is handled", ctrl_o.handle_device_packet(real_c2), True)
got_o = {d.info.device_type: d.info.state for d in ctrl_o.devices.values()}
check("only the outside temperature becomes an entity", got_o, {"heating:outsidetemp": 2.0})
check("the AI mode is kept for the diagnostics", ctrl_o.special_function, {"outside_temp": 2.0, "ai_mode": True})
check("nothing is kept before the first 0xC2 frame", new_ctrl().special_function, None)
check("outside temperature with the half-degree and sign bits",
      ctrl_o.parse_special_function(bytearray.fromhex("02280ac27082" "0132" "23" "00"))["outside_temp"], -2.0)
check("half degree", ctrl_o.parse_special_function(bytearray.fromhex("02280ac27042" "0132" "23" "00"))["outside_temp"], 2.5)
check("AI mode off", ctrl_o.parse_special_function(bytearray.fromhex("02280ac27002" "0232" "23" "00"))["ai_mode"], False)
check("a mode outside the valid set is ignored", ctrl_o.parse_special_function(bytearray.fromhex("02280ac27002" "0332" "23" "00")), None)
check("an outside temperature above 60 is ignored", ctrl_o.parse_special_function(bytearray.fromhex("02280ac2703d" "0132" "23" "00")), None)

# --- duty cycle on RS-485 ---------------------------------------------------
import asyncio as _aio

ctrl_d = new_ctrl()
ctrl_d.hub_id = "hub"
ctrl_d.devices = {}
ctrl_d.entity_groups = {}
ctrl_d.timestamp = 0
ctrl_d.add_device_callback = lambda signal, device: None


def _read(on=True, setpoint=22.0, current=21.0):
    return {"hvac_mode": "heat" if on else "off", "hvac_action": "idle",
            "set_temperature": setpoint, "current_temperature": current}


def _feed(**kw):
    ctrl_d.set_device("thermostat_1", ctrl_d._thermostat_state(1, _read(**kw)))


def _queued():
    return [(q["sub_type"], q["value"]) for q in ctrl_d.queue.queue]


def _pulse(ctrl_str, ack=True):
    """Send a duty pulse, answer every queued packet (ACK or give up), and
    return (what was queued, the exception or None)."""
    async def run():
        task = _aio.ensure_future(ctrl_d._send_duty_pulse(1, ctrl_str))
        await _aio.sleep(0)
        queued = _queued()
        for q in list(ctrl_d.queue.queue):
            await ctrl_d.queue.delete(q)
            ctrl_d._settle(q, ack)
        try:
            await task
        except Exception as ex:  # noqa: BLE001
            return queued, ex
        return queued, None
    return _aio.run(run())


_feed()
st_d = ctrl_d.devices["bestin_thermostat_1"].info.state
check("RS-485 thermostat offers the duty-cycle presets",
      "duty_cycle" in st_d["preset_modes"], True)
check("RS-485 room settings on", ctrl_d.room_settings(), (True, True))
_aio.run(ctrl_d.enqueue_command("bestin_thermostat_1", None, preset_mode="duty_cycle"))
check("preset picked on RS-485", ctrl_d.duty_cycle.has_preset(1), True)
check("picking duty_cycle sends nothing by itself", _queued(), [])
# a pulse while on at 22: only the raised setpoint goes out, rounded to 0.5
_aio.run(ctrl_d._put_task("thermostat", 1, 0, "set_temperature", 22.5))
# while that is queued, a stale read is not taken as a change at the wall
before = ctrl_d.duty_cycle.rooms[1].last_report
_feed(on=False, setpoint=19.0)
check("no wall report while a command is queued",
      ctrl_d.duty_cycle.rooms[1].last_report, before)
ctrl_d.queue.queue.clear()
ctrl_d._room_last[1] = (True, 22.0, 21.0)
queued, err = _pulse("on/22.3")
check("pulse sends only what differs", queued, [("set_temperature", 22.5)])
check("an ACKed pulse goes through", err, None)
# off: off first, then the user's setpoint
ctrl_d._room_last[1] = (True, 22.5, 21.0)
queued, err = _pulse("off/22")
check("off goes out first, then the setpoint", queued,
      [("mode", False), ("set_temperature", 22.0)])
# the queue gave up (no ACK after every try): the pulse fails, so the
# controller backs off and tries again instead of counting it sent
ctrl_d._room_last[1] = (True, 22.0, 21.0)
queued, err = _pulse("off/22", ack=False)
check("a pulse with no ACK raises", (queued, type(err).__name__),
      ([("mode", False)], "RuntimeError"))
# nothing differs: nothing queued, nothing to wait for
ctrl_d._room_last[1] = (False, 22.0, 21.0)
queued, err = _pulse("off/22")
check("a pulse with nothing to send returns at once", (queued, err), ([], None))
# turning the room off from HA pauses the preset
ctrl_d._room_last[1] = (True, 22.0, 21.0)
_aio.run(ctrl_d.enqueue_command("bestin_thermostat_1", None, mode=False))
check("off from HA pauses the preset", ctrl_d.duty_cycle.rooms[1].paused, True)
check("off from HA is sent", _queued(), [("mode", False)])
ctrl_d.queue.queue.clear()
ctrl_d._room_last[1] = (False, 22.0, 21.0)
_aio.run(ctrl_d.enqueue_command("bestin_thermostat_1", None, mode=True))
check("on from HA resumes the preset", ctrl_d.duty_cycle.rooms[1].paused, False)
check("resume leaves the sending to the controller", _queued(), [])
# a new target while cycling is the controller's to apply
_aio.run(ctrl_d.enqueue_command("bestin_thermostat_1", None, set_temperature=23.0))
check("target while cycling", ctrl_d.duty_cycle.rooms[1].user_setpoint, 23.0)
check("target while cycling sends nothing now", _queued(), [])
# the same read every second does not rewrite the state
_feed(on=True, setpoint=23.0, current=21.2)
first = ctrl_d.devices["bestin_thermostat_1"].info.state
check("the same read keeps the same state",
      ctrl_d._thermostat_state(1, _read(on=True, setpoint=23.0, current=21.2)) is first, True)
check("restore is available", ctrl_d.restore_duty_cycle_state(2, "eco", 20.0, True), True)
check("setpoint clamped to the controller range",
      (setattr(ctrl_d, "heating_info", {"min_temp": 10, "max_temp": 30}),
       ctrl_d._clamp_setpoint(35.2))[1], 30.0)

print()
print("FAILURES:", failures if failures else "none")
sys.exit(1 if failures else 0)
