import asyncio
import time
from collections import deque
from datetime import datetime
from typing import Any, Callable

from homeassistant.components.climate.const import (
    SERVICE_SET_TEMPERATURE,
    ATTR_HVAC_MODE,
    ATTR_PRESET_MODE,
    ATTR_PRESET_MODES,
    ATTR_CURRENT_TEMPERATURE,
    ATTR_HVAC_ACTION,
    HVACAction,
    HVACMode,
)
from homeassistant.components.fan import SERVICE_SET_PERCENTAGE
from homeassistant.components.light import ColorMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.const import ATTR_STATE, WIND_SPEED
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event

from .const import (
    LOGGER,
    DEFAULT_MAX_SEND_RETRY,
    DEFAULT_PACKET_VIEWER,
    BRAND_PREFIX,
    PRESET_NV,
    PRESET_NONE,
    MAIN_DEVICES,
    DEVICE_PLATFORM_MAP,
    PLATFORM_SIGNAL_MAP,
    SPEED_INT_LOW,
    SPEED_INT_MEDIUM,
    SPEED_INT_HIGH,
    DeviceProfile,
    DeviceInfo,
    DOMAIN,
)
from .duty_cycle import (
    PRESET_MODES_DUTY,
    DutyCycleController,
    preset_setpoint,
)
from .iparkapp_const import (
    CONF_BOOST_MINUTES,
    CONF_DUTY_MIN_REST,
    CONF_DUTY_PULSE_ORDER,
    ROOM_PROBE_RANGE,
    night_setback_from_options,
    room_night_pulses,
    room_temp_sensor_key,
    room_valve_open_minutes,
    slab_upkeep_from_options,
)
from .room_sensor import room_sensor_reading, room_temperature, seed_room_history

# 듀티 사이클 상태를 climate 속성으로 보여 주는 키 (center.py 와 같아요).
# Duty-cycle keys shown as climate attributes (the same as center.py).
DUTY_CYCLE_KEYS = (
    "duty_cycle_valve_open_s", "duty_cycle_rest_s", "duty_cycle_pct", "duty_cycle_phase",
    "duty_cycle_night_setback", "duty_cycle_upkeep", "duty_cycle_wallpad_offset",
    "duty_cycle_sensor_quiet_min", "duty_cycle_control_temp",
    "duty_cycle_trim", "duty_cycle_boost_until",
    "duty_cycle_wall_setpoint", "duty_cycle_wall_setpoint_low",
)
# 온도조절기 상태는 1초쯤마다 와요. 제어기에는 바뀔 때와 이만큼마다만 넘겨요.
# Thermostat status arrives about every second; the controller gets it when
# it changes and otherwise this often.
DUTY_FEED_S = 30
# 듀티 펄스가 큐에서 ACK 를 기다리는 시간 (초).
# How long a duty pulse waits for its queued packets to be ACKed (seconds).
DUTY_QUEUE_WAIT_S = 15

ENERGY_BYTE_RANGE = {
    "electric": (slice(8, 12), slice(8, 12)),
    "gas": (slice(32, 36), slice(25, 29)),
    "heat": (slice(40, 44), slice(40, 44)),
    "hotwater": (slice(24, 28), slice(24, 28)),
    # 찬물 누계도 다른 계량기처럼 4바이트예요. 예전에는 첫 바이트를 건너뛰어
    # 1,695 m³ 가 695 m³ 로 읽혔어요 (#3 진단). AIO 형식은 표본이 없어 그대로 둬요.
    # The cold water total is 4 bytes like the other meters. Skipping the
    # first byte read 1,695 m3 as 695 m3 (seen in #3's diagnostics). The AIO
    # layout has no sample, so it is left as it was.
    "water": (slice(16, 20), slice(17, 20)),
}


class AsyncQueue:
    """FIFO queue for outgoing commands, with a non-moving peek.

    get() used to pop the head and re-append it, so every received frame rotated
    the queue and delete() then removed whatever was at the head, not
    necessarily the command that was handled: unsent commands were dropped and
    acknowledged ones were sent again (#14). get() now only peeks, and
    delete(item) removes the command that was handled.
    """

    def __init__(self):
        self.queue: deque = deque()

    async def put(self, item):
        """Append an item to the tail"""
        self.queue.append(item)

    async def get(self):
        """Return the head item without removing it (None if empty)"""
        return self.queue[0] if self.queue else None

    async def delete(self, item=None):
        """Remove `item` (matched by identity), or the head when omitted.

        An item that is already gone removes nothing and returns None.
        """
        if not self.queue:
            return None
        if item is None or self.queue[0] is item:
            return self.queue.popleft()
        for i, queued in enumerate(self.queue):
            if queued is item:
                del self.queue[i]
                return queued
        return None

    async def size(self):
        """Function to return the size of the queue"""
        return len(self.queue)


def gen2_state_layout(packet: bytes) -> tuple[int, int] | None:
    """Gen2 방 상태 답(0x91)의 (조명 레코드 수, 콘센트 레코드 수). 길이가 안 맞으면 None.

    머리 17바이트, 조명 레코드 13바이트씩, 콘센트 레코드 14바이트씩, 체크섬
    1바이트예요. 콘센트 수는 packet[11] 이고 조명 수는 길이로 정해져요.
    (light records, outlet records) of a Gen2 room status reply (0x91), or
    None when the length does not fit: a 17-byte head, 13-byte light records,
    14-byte outlet records and a 1-byte checksum. packet[11] is the outlet
    count; the light count follows from the length.
    """
    if len(packet) < 18 or packet[1] & 0xF0 != 0x30:
        return None
    o_count = packet[11]
    rest = len(packet) - 18 - 14 * o_count
    if rest < 0 or rest % 13:
        return None
    return rest // 13, o_count


class BestinController:
    """Controller for managing Bestin devices and communication."""
    # all-room heating summary (0xA1); None until the first reply
    heating_summary: dict | None = None
    # heating controller device info (0x81); None until the first reply
    heating_info: dict | None = None
    # last 0xC2 reply (outside temperature, AI mode); None until the first one
    special_function: dict | None = None

    def __init__(
        self, 
        hass: HomeAssistant,
        entry: ConfigEntry,
        entity_groups: dict[str, set[str]],
        hub_id: str, 
        connection,
        add_device_callback: Callable,
    ) -> None:
        """Initialize the BestinController."""
        self.hass = hass
        self.entry = entry
        self.entity_groups = entity_groups
        self.hub_id = hub_id
        self.connection = connection
        self.add_device_callback = add_device_callback
        self.gateway_type: str = entry.data["gateway_mode"][0]
        self.room_to_command: dict[bytes] = entry.data["gateway_mode"][1]
        
        self.devices: dict[str, DeviceProfile] = {}
        self.queue = AsyncQueue()
        self.tasks: list[asyncio.Task] = []
        self.timestamp = 0

        # v1.4.23: 진단용 패킷 통계 (메모리에만, 늘 켜짐). 처리하지 못한 패킷
        # 종류가 보이면 지원하지 않는 게이트웨이나 빠진 장치를 알 수 있습니다.
        # Diagnostics packet stats (v1.4.23; memory only, always on). Packet
        # types that arrive but are never handled point at an unsupported
        # gateway or a device we don't parse.
        self.packets_total = 0
        self.packet_types: dict[str, dict[str, int]] = {}
        self.recent_packets: deque[dict] = deque(maxlen=50)

        # 방 온도 센서 (기기 페이지에서 골라요) / Room sensors, picked on the
        # device page.
        options = entry.options or {}
        self.room_sensors: dict[int, str] = {
            room: entity_id
            for room in ROOM_PROBE_RANGE
            if (entity_id := options.get(room_temp_sensor_key(room)))
        }
        self._room_sensor_unsub: dict[int, Any] = {}
        self._seeded_rooms: set[int] = set()
        # 방마다 마지막 온도조절기 읽기 (켜짐, 설정, 현재) 와 제어기에 넘긴 때.
        # Each room's last thermostat read (on, setpoint, current) and when
        # the controller last got it.
        self._room_last: dict[int, tuple[bool, float, float]] = {}
        self._room_fed: dict[int, tuple[float, tuple[bool, float]]] = {}
        # 방마다 마지막 원래 읽기와 그때 / Each room's last raw read and when.
        self._room_raw: dict[int, tuple[dict, float]] = {}
        # 슬로우 듀티 사이클: 2.0 과 iPark 앱 방식과 같은 제어기예요. 여기서는
        # 켜기/끄기와 온도를 RS-485 패킷으로 바로 보내요.
        # The slow duty cycle: the same controller as on 2.0 and the iPark app
        # route. Here its on/off and setpoint go straight out as RS-485 packets.
        self.duty_cycle = DutyCycleController(
            send_command=self._send_duty_pulse,
            on_state_change=self._duty_cycle_changed,
            pulse_order=options.get(CONF_DUTY_PULSE_ORDER),
            room_pulse_min=room_valve_open_minutes(options),
            night_setback=night_setback_from_options(options),
            slab_upkeep=slab_upkeep_from_options(options),
            room_night_pulses=room_night_pulses(options),
            boost_minutes=options.get(CONF_BOOST_MINUTES),
            min_rest_minutes=options.get(CONF_DUTY_MIN_REST),
            # 펄스는 다른 명령처럼 큐가 ACK 가 올 때까지 다시 보내요. 제어기는
            # 따로 읽어 확인하거나 다시 보내지 않아요.
            # Pulses are resent by the queue until ACKed, like every other
            # command; the controller does no read-back or resends of its own.
            acked=True,
        )

    async def start(self):
        """Start the controller tasks"""
        self.tasks = [
            self.hass.loop.create_task(self.process_incoming_data()),
            self.hass.loop.create_task(self.process_queue_data())
        ]
        self._track_room_sensors()
        self.duty_cycle.start(self.hass)
        await asyncio.sleep(1)

    async def stop(self):
        """Stop the controller tasks"""
        for unsub in self._room_sensor_unsub.values():
            unsub()
        self._room_sensor_unsub = {}
        # 켜는 구간인 방은 사용자 온도로 돌려놓고, 그 패킷이 나갈 때까지
        # 잠깐 기다린 뒤 멈춰요.
        # Rooms mid-pulse go back to the user's setpoint; wait briefly for
        # those packets to go out before stopping.
        await self.duty_cycle.stop()
        deadline = time.monotonic() + 5
        while self.tasks and self.queue.queue and time.monotonic() < deadline:
            await asyncio.sleep(0.1)
        if self.tasks:
            for task in self.tasks:
                task.cancel()
            # 작업이 정말 멈출 때까지 기다립니다. 안 그러면 언로드 뒤에도
            # 잠깐 돌 수 있습니다 (laz- 의 포크).
            # Wait until the tasks have really stopped, or they can run
            # briefly after unload (from laz-'s fork).
            await asyncio.gather(*self.tasks, return_exceptions=True)
            self.tasks = []

    @property
    def is_alive(self) -> bool:
        """Check if the connection is alive"""
        return self.connection.is_connected()
    
    async def receive_data(self) -> bytes:
        """Receive data if the connection is alive"""
        if self.is_alive:
            return await self.connection.receive()

    async def send_data(self, packet: bytearray):
        """Send data if the connection is alive"""
        if self.is_alive:
            if self.gateway_type == "Gen2":
                interval = 0.22
            else:
                interval = 0.12
            await self.connection.send(packet, interval)

    def calculate_checksum(self, packet: bytearray) -> int:
        """Calculate the checksum for a packet"""
        checksum = 3
        for i in range(len(packet) - 1):
            checksum ^= packet[i]
            checksum = (checksum + 1) & 0xFF
        return checksum
    
    def verify_checksum(self, packet: bytes) -> bool:
        """Verify the checksum of a packet"""
        if len(packet) < 6:
            return False
        
        checksum = 3
        for byte in packet[:-1]:
            checksum ^= byte
            checksum = (checksum + 1) & 0xFF
        return checksum == packet[-1]

    def get_devices_from_domain(self, domain: str) -> list:
        """Get devices from a specific domain"""
        entity_list = self.entity_groups.get(domain, set())
        return [
            self.devices[uid]
            for uid in entity_list
            if uid in self.devices
        ]

    def make_light_packet(
        self, timestamp: int, room_id: int, pos_id: int, sub_type: str, value: bool | int
    ) -> bytearray:
        """Create a packet for light control"""
        aio_gateway = self.gateway_type == "AIO"
        onoff_value = 0x01 if value else 0x00
        onoff_value2 = 0x04 if value else 0x00
        position_flag = 0x80 if value else 0x00
        
        if aio_gateway:
            room_id_conv = 0x50 + room_id
            packet = self.make_common_packet(room_id_conv, 0x0A, 0x12, timestamp)
            packet[5] = onoff_value
            packet[6] = 10 if pos_id == 4 else 1 << pos_id
        elif self.gateway_type == "Gen2":
            room_id_conv = 0x30 + room_id
            packet = self.make_common_packet(room_id_conv, 0x0E, 0x21, timestamp)
            
            pos_id += 1
            onoff_value = 0x01 if value else 0x02
            
            packet[5:13] = [
                0x01, 0x00, pos_id, onoff_value, 0xFF, 0xFF, 0x00, 0xFF
            ]
            if not isinstance(value, bool):
                packet[8] = 0xFF
                if sub_type == ColorMode.BRIGHTNESS:
                    packet[9] = value
                else:
                    packet[10] = value
        else:
            packet = self.make_common_packet(0x31, 0x0D, 0x01, timestamp)
            packet[5] = room_id & 0x0F
            packet[6] = (0x01 << pos_id) | position_flag
            packet[11] = onoff_value2

        packet[-1] = self.calculate_checksum(packet)
        return packet
    
    def make_outlet_packet(
        self, timestamp: int, room_id: int, pos_id: int, sub_type: str | None, value: bool
    ) -> bytearray:
        """Create a packet for outlet control"""
        aio_gateway = self.gateway_type == "AIO"
        onoff_value = 0x01 if value else 0x02
        onoff_value2 = (0x09 << pos_id) if value else 0x00
        position_flag = 0x80 if value else 0x00

        if aio_gateway:
            room_id_conv = 0x50 + room_id 
            packet = self.make_common_packet(room_id_conv, 0x0C, 0x12, timestamp)
        elif self.gateway_type == "Gen2":
            room_id_conv = 0x30 + room_id
            packet = self.make_common_packet(room_id_conv, 0x09, 0x22, timestamp)
        else:
            packet = self.make_common_packet(0x31, 0x0D, 0x01, timestamp)
            packet[5] = room_id & 0x0F

        if aio_gateway:
            packet[8] = 0x01
            packet[9] = (pos_id + 1) & 0x0F
            packet[10] = onoff_value >> (onoff_value + 3) if sub_type else onoff_value
        elif self.gateway_type == "Gen2":
            packet[5] = 0x01
            packet[6] = (pos_id + 1) & 0x0F
            packet[7] = 0x01 if value else 0x02
            if sub_type == "standbycut":
                packet[7] *= 0x10
        else:
            if sub_type == "standbycut":
                packet[8] = 0x83 if value else 0x03
            else:
                packet[7] = (0x01 << pos_id) | position_flag
                packet[11] = onoff_value2

        packet[-1] = self.calculate_checksum(packet)
        return packet
    
    def make_thermostat_packet(
        self, timestamp: int, room_id: int, pos_id: int, sub_type: str, value: bool | float
    ) -> bytearray:
        """Create a packet for thermostat control"""
        packet = self.make_common_packet(0x28, 14, 0x12, timestamp)
        packet[5] = room_id & 0x0F
        
        if sub_type == SERVICE_SET_TEMPERATURE:
            value_int = int(value)
            value_float = value - value_int
            packet[7] = value_int & 0xFF
            if value_float != 0:
                packet[7] |= 0x40
        else:
            packet[6] = 0x01 if value else 0x02

        packet[-1] = self.calculate_checksum(packet)
        return packet
    
    def make_gas_packet(
        self, timestamp: int, room_id: int, pos_id: int, sub_type: str, value: bool
    ) -> bytearray:
        """Create a packet for gas control"""
        # 밸브마다 머리 바이트가 다릅니다. 예전에는 늘 0x31 이라 gas_1 을
        # 잠그면 첫 밸브에 명령이 갔습니다 (laz- 의 포크).
        # Each valve has its own header. It was always 0x31, so closing
        # gas_1 went to the first valve (from laz-'s fork).
        header = 0x31 + (room_id if room_id in (0, 1) else 0)
        packet = bytearray(
            [0x02, header, 0x02, timestamp & 0xFF, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]
        )
        packet[-1] = self.calculate_checksum(packet)
        return packet
    
    def make_doorlock_packet(
        self, timestamp: int, room_id: int, pos_id: int, sub_type: str, value: bool
    ) -> bytearray:
        """Create a packet for doorlock control"""
        packet = bytearray(
            [0x02, 0x41, 0x02, timestamp & 0xFF, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00]
        )
        packet[-1] = self.calculate_checksum(packet)
        return packet

    def make_fan_packet(
        self, timestamp: int, room_id: int, pos_id: int, sub_type: str, value: bool | int
    ) -> bytearray:
        """Create a packet for fan control"""
        packet = bytearray(
            [0x02, 0x61, 0x00, timestamp & 0xFF, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]
        )
        if sub_type == SERVICE_SET_PERCENTAGE:
            packet[2] = 0x03
            packet[6] = value
        elif sub_type == ATTR_PRESET_MODE:
            packet[2] = 0x07
            packet[5] = 0x10 if value else 0x00
        else:
            packet[2] = 0x01
            packet[5] = 0x01 if value else 0x00
            packet[6] = 0x01

        packet[-1] = self.calculate_checksum(packet)
        return packet
    
    @callback
    async def enqueue_command(self, device_id: str, value: Any, **kwargs: dict | None):
        """Enqueue a command for a device"""
        parts = device_id.split("_")
        device_type = parts[1]
        room_id = int(parts[2])
        pos_id = 0
        sub_type = None

        # 온도조절기는 2.0, iPark 앱 방식과 같은 듀티 사이클을 써요.
        # Thermostats use the same duty cycle as 2.0 and the iPark app route.
        if device_type == "thermostat" and await self._thermostat_command(room_id, kwargs):
            return
        if kwargs and ("preset_mode" in kwargs or "preset" in kwargs):
            preset = kwargs.get("preset_mode") or kwargs.get("preset")
            value = preset_setpoint(preset)
            if value is None:
                LOGGER.warning(f"Unknown preset {preset!r} ignored")
                return
            sub_type = SERVICE_SET_TEMPERATURE
            kwargs = None  # handled
        if kwargs:
            sub_type, value = next(iter(kwargs.items()))
        if len(parts) == 4 and not parts[3].isdigit():
            sub_type = parts[3]
        elif len(parts) == 4 and parts[3].isdigit():
            pos_id = int(parts[3])
        if len(parts) > 4:
            pos_id = int(parts[4])
            sub_type = parts[3]

        await self._put_task(device_type, room_id, pos_id, sub_type, value)

    async def _put_task(
        self, device_type: str, room_id: int, pos_id: int, sub_type: str | None, value: Any,
        done: asyncio.Future | None = None,
    ) -> None:
        """명령 하나를 큐에 넣어요 / Queue one command.

        done 이 있으면 ACK 에 True, 다 시도해도 없으면 False 가 들어가요.
        With `done`, it gets True on the ACK and False when the tries run out.
        """
        queue_task = {
            "done": done,
            "send_retry": 1,
            "timestamp": self.timestamp,
            "device_type": device_type,
            "room_id": room_id,
            "pos_id": pos_id,
            "sub_type": sub_type,
            "value": value,
            "command_packet": None,
            "acknowledgment": None,
        }
        LOGGER.debug(f"Create queue task: {queue_task}")
        await self.queue.put(queue_task)

    # ------------------------------------------------------------------
    # 슬로우 듀티 사이클 / Slow duty cycle
    # ------------------------------------------------------------------

    def room_settings(self) -> tuple[bool, bool]:
        """기기 페이지에 둘 방별 설정 / Per-room settings for the device page:
        (thermometer, valve open time). Every room here has both."""
        return True, True

    def _thermostat_pending(self, room: int) -> bool:
        """이 방 온도조절기 명령이 아직 큐에 있나 / Is a thermostat command
        for this room still queued (sent but not acknowledged, or not sent)?"""
        return any(
            q["device_type"] == "thermostat" and q["room_id"] == room
            for q in self.queue.queue
        )

    def _clamp_setpoint(self, temp: float) -> float:
        """0.5 도 단위, 온도조절기 범위 안 / 0.5 degree steps, within the
        heating controller's range when it has reported one."""
        temp = round(temp * 2) / 2
        info = self.heating_info or {}
        low, high = info.get("min_temp"), info.get("max_temp")
        if isinstance(low, int) and not isinstance(low, bool):
            temp = max(temp, float(low))
        if isinstance(high, int) and not isinstance(high, bool):
            temp = min(temp, float(high))
        return temp

    async def _send_room(
        self, room: int, on: bool, setpoint: float, wait: bool = False
    ) -> None:
        """켜짐과 온도를 맞춰요 / Bring a room to on/off at a setpoint.

        RS-485 는 온도와 켜기/끄기가 따로인 패킷이에요. 다른 것만 보내고,
        켤 때는 온도부터, 끌 때는 끄기부터 보내요.
        On RS-485 the setpoint and on/off are separate packets. Only what
        differs goes out: the setpoint first when turning on, off first when
        turning off.
        """
        setpoint = self._clamp_setpoint(setpoint)
        last = self._room_last.get(room)
        temp_task = (SERVICE_SET_TEMPERATURE, setpoint)
        mode_task = ("mode", on)
        tasks = [temp_task, mode_task] if on else [mode_task, temp_task]
        # 이 방 명령이 이미 큐에 있으면 마지막 읽기를 믿을 수 없어 다 보내요.
        # With a command for this room already queued, the last read can't be
        # trusted, so everything goes out.
        known = last is not None and not self._thermostat_pending(room)
        waits: list[asyncio.Future] = []
        for sub_type, value in tasks:
            if known:
                if sub_type == "mode" and last[0] == on:
                    continue
                if sub_type != "mode" and last[1] == setpoint:
                    continue
            done = asyncio.get_running_loop().create_future() if wait else None
            if done is not None:
                waits.append(done)
            await self._put_task("thermostat", room, 0, sub_type, value, done)
        if not waits:
            return
        try:
            results = await asyncio.wait_for(asyncio.gather(*waits), DUTY_QUEUE_WAIT_S)
        except asyncio.TimeoutError as ex:
            raise RuntimeError(f"room {room}: no ACK within {DUTY_QUEUE_WAIT_S} s") from ex
        if not all(results):
            raise RuntimeError(f"room {room}: no ACK after every try")

    async def _send_duty_pulse(self, room: int, ctrl: str) -> None:
        """제어기가 보내는 "on/23" 같은 명령 / A "on/23"-style command from
        the controller.

        다른 명령처럼 큐가 ACK 가 올 때까지 다시 보내요. ACK 가 끝내 안 오면
        예외가 나서 제어기가 조금 뒤에 다시 보내요.
        The queue resends it until ACKed, as for every other command. With no
        ACK at all it raises, and the controller tries again a little later.
        """
        verb, _, temp = ctrl.partition("/")
        await self._send_room(room, verb == "on", float(temp), wait=True)

    def _feed_duty(self, room: int, force: bool = False) -> None:
        """마지막 읽기를 제어기에 넘겨요 / Hand the last read to the controller.

        이 방 명령이 아직 큐에 있으면 넘기지 않아요. 온도와 켜기 패킷 사이의
        중간 상태를 벽 조작으로 볼 수 있어서요.
        Not while a command for this room is still queued: the state between
        the setpoint and on/off packets would look like a change at the wall.
        """
        last = self._room_last.get(room)
        if last is None or self._thermostat_pending(room):
            return
        report = (last[0], last[1])
        now = time.monotonic()
        fed = self._room_fed.get(room)
        if not force and fed is not None and fed[1] == report and now - fed[0] < DUTY_FEED_S:
            return
        self._room_fed[room] = (now, report)
        self.duty_cycle.upsert_current_temp(room, last[2])
        self.duty_cycle.wall_report(room, last[0], last[1])

    def _thermostat_state(self, room: int, state: dict) -> dict:
        """읽은 온도조절기 상태에 프리셋, 방 센서, 듀티 사이클을 더해요 / Add
        presets, the room sensor and the duty cycle to a thermostat read."""
        current = state[ATTR_CURRENT_TEMPERATURE]
        self._room_last[room] = (
            state[ATTR_HVAC_MODE] == HVACMode.HEAT, state[SERVICE_SET_TEMPERATURE], current
        )
        self._feed_duty(room)
        # 같은 읽기가 1초마다 와요. 그대로면 30초 동안은 지금 상태를 둬요
        # (추정 온도 같은 값이 매초 상태를 새로 쓰지 않게).
        # The same read comes every second. Unchanged, the current state
        # stands for 30 s, so time-based values like the estimate don't
        # rewrite the state every second.
        now = time.monotonic()
        raw = self._room_raw.get(room)
        existing = self.devices.get(f"{BRAND_PREFIX}_thermostat_{room}")
        if (
            raw is not None and raw[0] == state and now - raw[1] < DUTY_FEED_S
            and existing is not None and isinstance(existing.info.state, dict)
        ):
            return existing.info.state
        self._room_raw[room] = (state, now)
        state = {**state, "preset_modes": list(PRESET_MODES_DUTY)}
        if room in self.room_sensors:
            entity_id = self.room_sensors[room]
            previous = (
                existing.info.state.get(ATTR_CURRENT_TEMPERATURE)
                if existing is not None and isinstance(existing.info.state, dict)
                else None
            )
            state["wallpad_temperature"] = current
            state["temperature_sensor"] = entity_id
            state[ATTR_CURRENT_TEMPERATURE] = room_temperature(
                self.hass, self.duty_cycle.room_temp(room), current, previous
            )
        state.update(self._duty_fields(room))
        return state

    def _duty_fields(self, room: int) -> dict:
        """방 상태에 넣을 프리셋과 듀티 사이클 값 / Preset and duty-cycle
        fields for a room's state (as on 2.0)."""
        st = self.duty_cycle.get_room(room)
        fields: dict[str, Any] = {ATTR_PRESET_MODE: st.preset if st else PRESET_NONE}
        if st is None:
            return fields
        telemetry = self.duty_cycle.telemetry(room)
        if telemetry:
            fields.update(telemetry)
        if self.duty_cycle.has_preset(room):
            # 켜는 구간에는 올린 온도가 보이니 사용자 온도를 보여 줘요.
            # Mid-pulse the raised setpoint shows; show the user's instead.
            fields[SERVICE_SET_TEMPERATURE] = st.user_setpoint
        return fields

    def _set_thermostat_fields(self, room: int, **fields: Any) -> None:
        """읽기를 기다리지 않고 방 상태를 고쳐요 / Update a room's state now."""
        device = self.devices.get(f"{BRAND_PREFIX}_thermostat_{room}")
        if device is None or not isinstance(device.info.state, dict):
            return
        state = {k: v for k, v in device.info.state.items() if k not in DUTY_CYCLE_KEYS}
        state.update(self._duty_fields(room))
        state.update(fields)
        self.set_device(f"thermostat_{room}", state)

    def _duty_cycle_changed(self, room: int, _state: Any) -> None:
        self._set_thermostat_fields(room)

    def restore_duty_cycle_state(
        self, room: int, preset: str, setpoint: float | None = None,
        heating: bool = False, pulse_at: datetime | None = None,
    ) -> bool:
        """HA 재시작 후 프리셋 복원 / Restore a room's preset after a restart."""
        return self.duty_cycle.restore_room(room, preset, setpoint, heating, pulse_at)

    async def _thermostat_command(self, room: int, kwargs: dict | None) -> bool:
        """프리셋과 듀티 사이클 방의 명령 / Presets, and commands for a
        duty-cycled room. True when handled here; False to send as usual.

        여기 climate 는 온도(set_temperature)와 켜기/끄기(mode)를 따로 보내요.
        The climate entity here sends the setpoint (set_temperature) and
        on/off (mode) separately.
        """
        kwargs = kwargs or {}
        preset = kwargs.get("preset_mode") or kwargs.get("preset")
        if preset is not None:
            profile = self.duty_cycle.set_preset(room, preset)
            if not profile.active:
                # 'none' 은 그 온도로 켜기만 해요. / 'none' just turns on at its temperature.
                await self._send_room(room, True, profile.canonical_setpoint_c)
            return True
        st = self.duty_cycle.get_room(room)
        last = self._room_last.get(room)
        if "mode" in kwargs:
            target = (
                st.user_setpoint if st is not None and st.user_setpoint is not None
                else last[1] if last is not None else None
            )
            if target is None:
                return False
            if not kwargs["mode"]:
                # 끄면 프리셋은 쉬어요. 켜면 다시 돌아요.
                # Turning a room off pauses its preset; turning it on resumes it.
                # 월패드 설정 온도는 그대로 실어 보내요 / The off carries the
                # wall setpoint unchanged.
                temp = self.duty_cycle.command_temp(room, target)
                self.duty_cycle.turn_off(room, target)
                await self._send_room(room, False, temp)
                return True
            active = self.duty_cycle.is_active_for(room)
            self.duty_cycle.set_setpoint(room, target)
            if active or self.duty_cycle.resume(room, target):
                self._set_thermostat_fields(room, **{ATTR_HVAC_MODE: HVACMode.HEAT})
                return True
            return False
        if SERVICE_SET_TEMPERATURE in kwargs:
            try:
                target = float(kwargs[SERVICE_SET_TEMPERATURE])
            except (TypeError, ValueError):
                return False
            if self.duty_cycle.is_active_for(room):
                # 다음 주기 판단에 쓰여요. / The controller applies it on its next tick.
                self.duty_cycle.set_setpoint(room, target)
                self._set_thermostat_fields(room, **{SERVICE_SET_TEMPERATURE: target})
                return True
            if self.duty_cycle.has_preset(room):
                # 쉬는 프리셋: 목표만 기억해요. 월패드 설정 온도는 밸브용이라
                # 그대로 둬요.
                # A paused preset only remembers the target; the wall setpoint
                # is the one the valve relies on and stays.
                self.duty_cycle.set_setpoint(room, target)
                await self._send_room(room, False, self.duty_cycle.command_temp(room, target))
                return True
        return False

    # ----- room sensors (as in center.py) -----------------------------------

    def _track_room_sensors(self) -> None:
        """고른 방 온도 센서를 따라가요 / Follow the mapped room sensors."""
        for room in list(self.room_sensors):
            self._follow_room_sensor(room)
        if self.room_sensors:
            LOGGER.info(
                "Using room sensors for %s",
                ", ".join(f"room {r}: {e}" for r, e in sorted(self.room_sensors.items())),
            )

    def _follow_room_sensor(self, room: int) -> None:
        """한 방의 센서를 (다시) 구독 / (Re)subscribe one room's sensor."""
        if (unsub := self._room_sensor_unsub.pop(room, None)) is not None:
            unsub()
        entity_id = self.room_sensors.get(room)
        if entity_id is None:
            return
        self._room_sensor_unsub[room] = async_track_state_change_event(
            self.hass, [entity_id], self._room_sensor_changed
        )

    def _seed_room(self, room: int) -> None:
        """방 하나의 월패드 차이를 기록에서 배우기 시작 / Start learning one
        room's wallpad difference from the recorder (once per sensor)."""
        self._seeded_rooms.add(room)
        device = self.devices.get(f"{BRAND_PREFIX}_thermostat_{room}")
        climate = (
            er.async_get(self.hass).async_get_entity_id("climate", DOMAIN, device.unique_id)
            if device is not None
            else None
        )
        self.hass.async_create_task(
            seed_room_history(
                self.hass, self.duty_cycle, room, self.room_sensors[room], climate
            )
        )

    def set_room_sensor(self, room: int, entity_id: str | None) -> None:
        """기기 페이지에서 방 온도계를 바꿈 / The device page picked a room's
        thermometer (None = the wallpad). Applies at once, no reload."""
        if self.room_sensors.get(room) == entity_id:
            return
        device = self.devices.get(f"{BRAND_PREFIX}_thermostat_{room}")
        self.duty_cycle.clear_sensor(room)
        self._seeded_rooms.discard(room)
        if entity_id:
            self.room_sensors[room] = entity_id
            self._follow_room_sensor(room)
            self._apply_room_sensor(room, self.hass.states.get(entity_id))
            return
        self.room_sensors.pop(room, None)
        self._follow_room_sensor(room)
        if device is None or not isinstance(device.info.state, dict):
            return
        state = dict(device.info.state)
        state.pop("temperature_sensor", None)
        wallpad = state.pop("wallpad_temperature", None)
        if wallpad is not None:
            state[ATTR_CURRENT_TEMPERATURE] = wallpad
        self.set_device(f"thermostat_{room}", state)

    @callback
    def _room_sensor_changed(self, event: Event) -> None:
        entity_id = event.data["entity_id"]
        for room, mapped in self.room_sensors.items():
            if mapped == entity_id:
                self._apply_room_sensor(room, event.data.get("new_state"))

    def _apply_room_sensor(self, room: int, sensor_state) -> None:
        self.duty_cycle.set_sensor_temp(room, *room_sensor_reading(sensor_state))
        last = self._room_last.get(room)
        device = self.devices.get(f"{BRAND_PREFIX}_thermostat_{room}")
        if last is None or device is None or not isinstance(device.info.state, dict):
            return  # 첫 읽기 전이에요. / Before the first read.
        state = dict(device.info.state)
        state["wallpad_temperature"] = last[2]
        state["temperature_sensor"] = self.room_sensors.get(room)
        state[ATTR_CURRENT_TEMPERATURE] = room_temperature(
            self.hass, self.duty_cycle.room_temp(room), last[2],
            state.get(ATTR_CURRENT_TEMPERATURE),
        )
        self.set_device(f"thermostat_{room}", state)
    
    def initial_device(self, device_id: str, sub_id: str | None, state: Any) -> dict:
        """Initialize a device"""
        device_type, device_room = device_id.split("_")
    
        did_suffix = f"_{sub_id}" if sub_id else ""
        device_id = f"{BRAND_PREFIX}_{device_id}{did_suffix}"
        # 표시명에는 식별자만 넣습니다. 친근한 유형 라벨은 device_info 레벨에서
        # 한 번만 붙으므로 여기서 또 넣으면 중복됩니다.
        # Entity name carries only room / sub-id; the friendly type label is
        # added once at device_info level. Otherwise names doubled
        # (e.g. "BESTIN Temper Temper 1").
        if sub_id:
            sub_id_parts = sub_id.split("_")
            device_name = f"{device_room} {' '.join(sub_id_parts)}".strip()
        else:
            device_name = f"{device_room}"
        
        if device_type not in ["energy"] and sub_id and not sub_id.isdigit():
            device_type = f"{device_type}:{''.join(filter(str.isalpha, sub_id))}"
        
        if device_type not in MAIN_DEVICES:
            uid_suffix = f"-{self.hub_id}"
        else:
            uid_suffix = ""
        unique_id = f"{device_id}{uid_suffix}"

        if device_id not in self.devices:
            if device_type not in DEVICE_PLATFORM_MAP:
                # 모르는 하위 종류는 KeyError 대신 건너뜁니다 (laz- 의 포크).
                # Skip an unknown sub-type instead of a KeyError (laz-'s fork).
                LOGGER.warning(f"Unknown device type '{device_type}', skipping")
                return None
            device_info = DeviceInfo(
                device_type=device_type,
                name=device_name,
                room=device_room,
                state=state,
                device_id=device_id,
            )
            self.devices[device_id] = DeviceProfile(
                enqueue_command=self.enqueue_command,
                domain=DEVICE_PLATFORM_MAP[device_type],
                unique_id=unique_id,
                info=device_info,
            )
        return self.devices[device_id]
    
    def set_device(self, device_id: str, state: Any, is_sub: bool = False):
        """Set the state of a device"""
        device_type, device_room = device_id.split("_")

        if device_type not in DEVICE_PLATFORM_MAP:
            LOGGER.error(f"Unsupported device type '{device_type}' in '{device_room}'")
            return
        
        sub_states = state.items() if is_sub else [(None, state)]
        for sub_id, sub_state in sub_states:
            device = self.initial_device(device_id, sub_id, sub_state)
            if device is None:
                continue

            if device_type not in ["energy"] and sub_id and not sub_id.isdigit():
                format_device = f"{device_type}:{''.join(filter(str.isalpha, sub_id))}"
                device_platform = DEVICE_PLATFORM_MAP[format_device]
            else:
                device_platform = DEVICE_PLATFORM_MAP[device_type]
            
            device_uid = device.unique_id
            device_info = device.info
            if device_uid not in self.entity_groups.get(device_platform, []):
                signal = PLATFORM_SIGNAL_MAP[device_platform]
                self.add_device_callback(signal, device)

            if device_info.state != sub_state:
                device_info.state = sub_state
                device.update_callbacks()

    def make_common_packet(
        self,
        header: int,
        length: int,
        packet_type: int,
        timestamp: int,
    ) -> bytearray:
        """Create a common packet structure"""
        packet = bytearray([
            0x02, 
            header & 0xFF, 
            length & 0xFF, 
            packet_type & 0xFF, 
            timestamp & 0xFF
        ])
        packet.extend(bytearray([0] * (length - 5)))
        return packet

    def parse_heating_summary(self, packet: bytes) -> dict | None:
        """Parse the all-room heating summary reply (0xA1).

        The wallpad polls (0x21) about once a second and the heating controller answers with every
        room in one packet: 02 28 <len> A1 <seq> <hour> <minute> <rooms> {<mode+valve> <setpoint>
        <current, 2 bytes>} x rooms <checksum>. It repeats what the per-room 0x91 packets carry, so it creates no
        entities and is kept for the diagnostics (cross-checking).
        """
        if len(packet) < 9:
            return None
        hour, minute, rooms = packet[5], packet[6], packet[7]
        if not (hour <= 23 and minute <= 59 and 1 <= rooms <= 8 and len(packet) == 8 + rooms * 4 + 1):
            return None
        entries = []
        for room in range(rooms):
            mode_byte, setpoint, now_hi, now_lo = packet[8 + room * 4: 12 + room * 4]
            if mode_byte & 0xE0 or setpoint & 0x80:
                return None
            entries.append({
                "mode": mode_byte & 0x0F,
                "heating": bool(mode_byte & 0x10),
                "setpoint": (setpoint & 0x3F) + (0.5 if setpoint & 0x40 else 0.0),
                "current": (now_hi * 256 + now_lo) / 10,
            })
        return {"time": f"{hour:02d}:{minute:02d}", "rooms": entries}

    def parse_heating_info(self, packet: bytes) -> dict | None:
        """Parse the heating controller's device info (0x81, 18 bytes).

        The wallpad asks (0x01) every 5 minutes and the heating controller answers 0x81.
        This is a fixed spec sheet, not a measurement: room count, supported features,
        settable temperature range, vendor and firmware date. Out-of-range frames give None.
        Field table: guide/rs485-protocol.md
        """
        if len(packet) != 18:
            return None
        rooms, flags1, flags2, min_temp, max_temp, vendor = packet[5:11]
        fw_year, fw_month, fw_day, fw_build, protocol_main, protocol_sub = packet[11:17]
        if not (1 <= rooms <= 8 and flags1 & 0xE0 == 0 and flags2 & 0xF0 == 0
                and 5 <= min_temp <= 20 and 21 <= max_temp <= 50
                and vendor >= 1 and 1 <= fw_month <= 12 and 1 <= fw_day <= 31):
            return None
        return {
            "rooms": rooms,
            "half_degree_step": bool(flags1 & 0x01),
            "outing": bool(flags1 & 0x02),
            "sleep": bool(flags1 & 0x04),
            "reservation": bool(flags1 & 0x08),
            "pause": bool(flags1 & 0x10),
            "ai": bool(flags2 & 0x01),
            "outside_temperature": bool(flags2 & 0x02),
            "boiler": bool(flags2 & 0x04),
            "leak": bool(flags2 & 0x08),
            "min_temp": min_temp,
            "max_temp": max_temp,
            "vendor": vendor,
            "firmware_date": f"{2000 + fw_year:04d}-{fw_month:02d}-{fw_day:02d}",
            "firmware_build": fw_build,
            "protocol_version": f"{protocol_main}.{protocol_sub}",
            "raw": bytes(packet[5:17]).hex(" "),
        }

    def parse_cutoff(self, packet: bytes) -> tuple[int, dict] | None:
        """Parse a standby-power cut-off unit's status reply (0x91; units 0x41–0x43).

        02 <40+unit> <len> 91 <seq> <circuits> <status per circuit> <checksum>. The status byte is
        laid out as follows:
          bits 0-1: 1 = mode true, 2 = mode false   (what "mode" means is not confirmed)
          bits 2-3: 4 = not cut, 8 = cut off        (power to the circuit is cut)
          bits 4-5: 0 = false, 16 or 32 = true      ("cut-off value status")
          bits 6-7: 0 = ok, 64 = overload error
        None for values outside the valid set.
        Returns (unit number, {sub id: bool}), sub ids like "overload_1" (name, circuit).
        """
        if len(packet) < 8 or packet[1] not in (0x41, 0x42, 0x43):
            return None
        circuits = packet[5]
        if not 1 <= circuits <= 8 or len(packet) != 7 + circuits:
            return None
        state: dict[str, bool] = {}
        for index in range(circuits):
            status = packet[6 + index]
            if status & 0x03 not in (1, 2) or status & 0x0C not in (4, 8):
                return None
            if status & 0x30 not in (0x00, 0x10, 0x20) or status & 0xC0 not in (0x00, 0x40):
                return None
            number = index + 1
            state[f"mode_{number}"] = status & 0x03 == 1
            state[f"cut_{number}"] = status & 0x0C == 8
            state[f"cutvalue_{number}"] = status & 0x30 != 0
            state[f"overload_{number}"] = status & 0xC0 == 0x40
        return packet[1] - 0x40, state

    def parse_special_function(self, packet: bytes) -> dict | None:
        """Parse the heating controller's special-function reply (0xC2, 10 bytes).

        The wallpad occasionally sends the outside temperature (whole degrees C) with 0x42 and the
        heating controller answers 0xC2: 02 28 0a C2 <seq> <outside temp> <AI mode> <2 unconfirmed
        bytes> <checksum>. Layout:
        outside temperature = bits 0-5 whole degrees, bit 6 = +0.5, bit 7 = negative; AI mode 1 = on, 2 = off.
        """
        if len(packet) != 10:
            return None
        outside, mode = packet[5], packet[6]
        if outside & 0x3F > 60 or mode not in (1, 2):
            return None
        temperature = (outside & 0x3F) + (0.5 if outside & 0x40 else 0.0)
        return {
            "outside_temp": -temperature if outside & 0x80 else temperature,
            "ai_mode": mode == 1,
        }

    def parse_thermostat(self, packet: bytearray) -> tuple[dict, int]:
        """Parse thermostat data from a packet"""
        room_id = packet[5] & 0x0F
        is_heating = bool(packet[6] & 0x01)
        target_temperature = (packet[7] & 0x3F) + (packet[7] & 0x40 > 0) * 0.5
        current_temperature = int.from_bytes(packet[8:10], byteorder="big") / 10.0
        hvac_mode = HVACMode.HEAT if is_heating else HVACMode.OFF
        # 0x10 비트는 켜져 있는 방이 지금 실제로 난방 중인지 알려 줍니다 (Camblin 의 포크).
        # 꺼진 방은 이 비트와 상관없이 OFF 입니다.
        # Bit 0x10 says whether a room that is on is heating right now (from
        # Camblin's fork). A room that is off is OFF whatever this bit says.
        if not is_heating:
            hvac_action = HVACAction.OFF
        elif packet[6] & 0x10:
            hvac_action = HVACAction.HEATING
        else:
            hvac_action = HVACAction.IDLE

        thermostat_state = {
            ATTR_HVAC_MODE: hvac_mode,
            ATTR_HVAC_ACTION: hvac_action,
            SERVICE_SET_TEMPERATURE: target_temperature,
            ATTR_CURRENT_TEMPERATURE: current_temperature,
        }
        return room_id, thermostat_state
    
    def parse_gas(self, packet: bytearray) -> tuple[int, bool]:
        """Parse gas data from a packet"""
        # 0x31 은 gas_0, 0x32 (두 번째 밸브) 는 gas_1 입니다 (laz- 의 포크).
        # 0x31 is gas_0, 0x32 (a second valve) is gas_1 (from laz-'s fork).
        room_id = packet[1] - 0x31
        gas_state = bool(packet[5])
        return room_id, gas_state
    
    def parse_doorlock(self, packet: bytearray) -> tuple[bool, int]:
        """Parse doorlock data from a packet"""
        room_id = 0
        doorlock_state = bool(packet[5] & 0xAE)
        return room_id, doorlock_state
    
    def parse_fan(self, packet: bytearray) -> tuple[dict, int]:
        """Parse fan data from a packet"""
        room_id = 0
        is_natural_ventilation = bool(packet[5] >> 4 & 1)
        preset_mode	= PRESET_NV if is_natural_ventilation else PRESET_NONE

        fan_state = {
            ATTR_STATE: bool(packet[5] & 0x01),
            WIND_SPEED: packet[6],
            "speed_list": [SPEED_INT_LOW, SPEED_INT_MEDIUM, SPEED_INT_HIGH],
            ATTR_PRESET_MODES: [PRESET_NV, PRESET_NONE],
            ATTR_PRESET_MODE: preset_mode,
        }
        return room_id, fan_state
    
    def parse_state_general(self, packet: bytearray) -> tuple[dict, int]:
        """Parse general state data from a packet"""
        state_general = {"light": {}, "outlet": {}}
        
        room_id = packet[5] & 0x0F
        if room_id == 1:
            iterations = (4, 3)
        else:
            iterations = (2, 2)

        for i in range(iterations[0]):
            light_state = bool(packet[6] & (0x01 << i))
            dc_value = int.from_bytes(packet[12:14], 'big') / 10.0
            state_general["light"][str(i)] = light_state
            state_general["light"]["dcvalue"] = dc_value

        for i in range(iterations[1]): 
            idx = 14 + 2 * i
            idx2 = idx + 2

            if len(packet) > idx2:
                value = int.from_bytes(packet[idx:idx2], byteorder="big")
                power_cons = value / 10.
            else:
                power_cons = 0.
            
            if i < 2:
                idx = 8 + 2 * i
                idx2 = idx + 2

                cut_value = int.from_bytes(packet[idx:idx2], byteorder="big")
                state_general["outlet"][f"cutvalue_{str(i)}"] = cut_value / 10

            outlet_state = bool(packet[7] & (0x01 << i))
            standby_cut = bool(packet[7] >> 4 & 1)

            state_general["outlet"][str(i)] = outlet_state
            state_general["outlet"]["standbycut"] = standby_cut
            state_general["outlet"][f"powercons_{str(i)}"] = power_cons

        return room_id, state_general
    
    def parse_state_gen2(self, packet: bytearray) -> tuple[dict, int]:
        """Parse Gen2 state data from a packet

        레코드의 첫 바이트가 기기 번호예요. 명령은 (번호 - 1)을 위치로 보내므로
        엔티티 번호도 기기 번호로 만들어요. 0x80 비트가 선 레코드는 빈 자리예요.
        A record's first byte is its device number. Commands address
        (number - 1), so entities are numbered by it too. A record with bit
        0x80 set is an empty slot.
        """
        state_gen2 = {"light": {}, "outlet": {}}
        room_id = packet[1] & 0x0F
        l_count, o_count = gen2_state_layout(packet)

        rec = 17
        for pos in range(l_count):
            number = packet[rec]
            if not number & 0x80:
                i = (number & 0x7F) - 1 if number & 0x7F else pos
                l_idx = rec + 1
                brightness, color_temp = packet[l_idx + 1], packet[l_idx + 2]
                dc_value = int.from_bytes(packet[l_idx + 8:l_idx + 10], byteorder="big") / 10

                # 밝기 조절이 없는 조명은 밝기와 색온도가 0 입니다. 예전에는 이런
                # 조명을 건너뛰어 엔티티가 생기지 않았습니다. light.py 는 0 이면
                # 켜기/끄기 전용으로 처리합니다. (pjb5592 님 포크에서 찾은 문제)
                # Lights without dimming report 0 brightness and color temperature.
                # They used to be skipped, so they never got an entity. light.py
                # treats 0 as on/off only. (Found in pjb5592's fork.)
                state_gen2["light"][str(i)] = {
                    ATTR_STATE: packet[l_idx] == 0x01,
                    ColorMode.BRIGHTNESS: brightness,
                    ColorMode.COLOR_TEMP: color_temp,
                }
                state_gen2["light"][f"dcvalue_{str(i)}"] = dc_value
            rec += 13

        for pos in range(o_count):
            number = packet[rec]
            if not number & 0x80:
                i = (number & 0x0F) - 1 if number & 0x0F else pos
                o_idx = rec + 1
                outlet_state = bool(packet[o_idx] & 0x01)
                standby_cut = bool(packet[o_idx] & 0x10)
                power_cons = int.from_bytes(packet[o_idx + 8:o_idx + 10], byteorder="big") / 10
                cut_value = int.from_bytes(packet[o_idx + 6:o_idx + 8], byteorder="big") / 10

                state_gen2["outlet"][str(i)] = outlet_state
                state_gen2["outlet"][f"standbycut_{str(i)}"] = standby_cut
                state_gen2["outlet"][f"powercons_{str(i)}"] = power_cons
                state_gen2["outlet"][f"cutvalue_{str(i)}"] = cut_value
            rec += 14

        return room_id, state_gen2

    def parse_state_aio(self, packet: bytearray) -> tuple[dict, int]:
        """Parse AIO state data from a packet"""
        state_aio = {"light": {}, "outlet": {}}
        room_id = packet[1] & 0x0F

        for i in range(packet[5]):
            light_state = bool(packet[6] & (1 << i))
            state_aio["light"][str(i)] = light_state

        for i in range(2):
            idx = 9 + 5 * i    # state
            idx2 = 10 + 5 * i  # consumption

            outlet_state = packet[idx] in [0x21, 0x11]
            standby_cut = packet[idx] in [0x11, 0x13, 0x12]
            power_cons = (packet[idx2] << 8 | packet[idx2 + 1]) / 10

            state_aio["outlet"][str(i)] = outlet_state
            state_aio["outlet"][f"standbycut_{str(i)}"] = standby_cut
            state_aio["outlet"][f"powercons_{str(i)}"] = power_cons

        return room_id, state_aio
    
    def parse_energy(self, packet: bytearray) -> dict:
        """Parse energy data from a packet"""
        index = 13
        energy_state = {}
        element_offset = 1 if self.gateway_type == "AIO" or len(packet) == 34 else 0

        if element_offset == 1:
            elements = ["electric", "water", "gas"] 
        else:
            elements = ["electric", "water", "hotwater", "gas", "heat"]

        for element in elements:
            total_value = float(packet[ENERGY_BYTE_RANGE[element][element_offset]].hex())
            realtime_value = int(packet[index:index + 2].hex())

            energy_state[element] = {"total": total_value, "realtime": realtime_value}
            index += 8

        return energy_state

    def validate_response(self, packet: bytes, queue: dict):
        """Validate the response packet against the queued command"""
        command_packet = queue.get("command_packet")
        if command_packet is None:
            # 명령을 아직 보내지 않았으면 맞춰 볼 것이 없습니다 (laz- 의 포크).
            # Nothing sent yet, so nothing to match (from laz-'s fork).
            return
        general_gateway = self.gateway_type == "General"
        header_byte = command_packet[1]

        offset = 2 if general_gateway and len(command_packet) == 10 else 3
        command_4bit = 0x9 if not general_gateway or header_byte == 0x28 else 0x8

        overview = (command_4bit << 4) | (command_packet[offset] & 0x0F)
        packet_value = packet[offset]

        if header_byte == packet[1] and (
            overview == packet_value or packet_value == 0x81
        ):
            queue["acknowledgment"] = packet

    async def send_packet_queue(self, queue: dict):
        """Send a packet from the queue"""
        # 만드는 함수가 없으면 None(...) 호출로 TypeError 가 나기 전에 기록하고
        # 건너뜁니다. (pjb5592 님 포크에서 찾은 문제)
        # With no maker, log and skip instead of calling None(...) and raising
        # TypeError. (Found in pjb5592's fork.)
        packet_maker = getattr(self, f"make_{queue['device_type']}_packet", None)
        if packet_maker is None:
            LOGGER.error("No packet maker for device '%s'", queue["device_type"])
            return
        command_packet = packet_maker(
            queue["timestamp"],
            queue["room_id"],
            queue["pos_id"],
            queue["sub_type"],
            queue["value"]
        )
        if command_packet is None:
            LOGGER.error("No packet maker for device '%s'", queue["device_type"])
            return
        queue["command_packet"] = command_packet

        # 다시 보내기는 debug 로만 남겨요. 응답 없는 명령 하나가 최근 로그를
        # 다 채우지 않게요. 성공과 실패 줄에 시도 횟수가 나와요.
        # Resends log at debug only, so one unanswered command doesn't fill the
        # recent log; the success and failure lines give the attempt count.
        (LOGGER.info if queue["send_retry"] == 1 else LOGGER.debug)(
            "Sending '%s' to '%s' (Packet: %s, Attempts: %d)",
            queue["value"], queue["device_type"], queue["command_packet"].hex(), queue["send_retry"]
        )
        queue["send_retry"] += 1
        queue["timestamp"] += 1
        await self.send_data(queue["command_packet"])

    def handle_device_packet(self, packet: bytes):
        """Handle a device packet"""
        packet_len = len(packet)
        header = packet[1]
        # 0xC2 is 10 bytes long but is not the length-less format of gas and ventilation (its third byte
        # is the length, 0x0a). Handled first so it cannot touch the sequence number.
        if header == 0x28 and packet_len == 10 and packet[3] == 0xC2:
            special = self.parse_special_function(packet)
            if special is None:
                return False
            # AI mode is read-only and has no entity; it is kept for the diagnostics.
            self.special_function = special
            self.set_device("heating_1", {"outside_temp": special["outside_temp"]}, is_sub=True)
            return True
        # 회로가 3개인 차단 장치의 답도 10바이트라서 (세 번째 바이트가 길이 0x0a) 도어락으로 잘못 읽혔습니다.
        # A cut-off unit with three circuits also answers in 10 bytes (third byte = length 0x0a) and was
        # read as a door lock. Real door lock packets never have 0x0a there.
        if header in (0x41, 0x42, 0x43) and packet_len == 10 and packet[2] == 0x0A:
            parsed = self.parse_cutoff(packet) if packet[3] == 0x91 else None
            if parsed is None:
                return False
            self.set_device(f"cutoff_{parsed[0]}", parsed[1], is_sub=True)
            return True
        command = packet[2] if packet_len == 10 else packet[3]
        room_id = device_state = device_id = None
        
        if packet_len >= 20 or packet_len in [7, 8]:
            self.timestamp = packet[4]
        elif packet_len == 10:
            self.timestamp = packet[3]

        if packet_len != 10 and command in [0x81, 0x82, 0x91, 0x92, 0xB2]:
            if header == 0x28:
                if packet[2] == 0x10:
                    room_id, device_state = self.parse_thermostat(packet)
                    device_id = f"thermostat_{room_id}"
                    # 프리셋, 방 센서, 듀티 사이클 / Presets, room sensor, duty cycle.
                    self.set_device(device_id, self._thermostat_state(room_id, device_state))
                    if room_id in self.room_sensors and room_id not in self._seeded_rooms:
                        self._seed_room(room_id)
                elif command == 0x81:
                    info = self.parse_heating_info(packet)
                    if info is not None:
                        self.heating_info = info
                        return True
            elif (
                (self.gateway_type == "General" and packet_len == 30) or
                (self.gateway_type == "AIO" and packet_len in [20, 22]) or
                (self.gateway_type == "Gen2" and command == 0x91 and packet[2] == packet_len
                 and gen2_state_layout(packet) is not None)
            ):
                room_id, device_state = getattr(
                    self, f"parse_state_{self.gateway_type}".lower()
                )(packet)
                for device, state in device_state.items():
                    device_id = f"{device}_{room_id}"
                    self.set_device(device_id, state, is_sub=True)
            elif header in (0x41, 0x42, 0x43):
                parsed = self.parse_cutoff(packet)
                if parsed is not None:
                    room_id, device_state = parsed
                    device_id = f"cutoff_{room_id}"
                    self.set_device(device_id, device_state, is_sub=True)
            elif header == 0xD1:
                device_state = self.parse_energy(packet)
                for room_id, state in device_state.items():
                    device_id = f"energy_{room_id}"
                    self.set_device(device_id, state, is_sub=True)
        elif packet_len == 10 and command != 0x00:
            parser_mapping = {
                0x31: (self.parse_gas, "gas"),
                0x32: (self.parse_gas, "gas"),
                0x41: (self.parse_doorlock, "doorlock"),
                0x61: (self.parse_fan, "fan"),
            }
            if header in parser_mapping:
                parse_func, device_type = parser_mapping[header]
                room_id, device_state = parse_func(packet)
                device_id = f"{device_type}_{room_id}"
                self.set_device(device_id, device_state)
        elif header == 0x28 and command in (0xA1, 0xA2):
            summary = self.parse_heating_summary(packet)
            if summary is not None:
                self.heating_summary = summary
                return True
        elif (packet_len == 10 and command == 0x00) or (packet_len in (6, 7) and command in (0x01, 0x02, 0x11, 0x21)) \
                or (header == 0x28 and ((packet_len == 13 and command == 0x22) or (packet_len == 11 and command == 0x42))):
            # The wallpad's own requests (status and device-info polls, 0x22 carrying the clock, 0x42 carrying the outside temperature):
            # nothing to read, the replies are handled separately.
            return True
        elif command not in [0x00, 0x11, 0x21, 0xA1]:
            pass
            #LOGGER.warning(f"Unknown device packet: {packet.hex()}")
        return device_id is not None

    def note_packet(self, packet: bytes, checksum_valid: bool, handled: bool) -> None:
        """패킷 종류별로 셉니다 / Count one packet by type (header/length/command)."""
        self.packets_total += 1
        length = len(packet)
        header = f"{packet[1]:02X}" if length > 1 else "--"
        command = (
            f"{packet[2]:02X}" if length == 10 else f"{packet[3]:02X}" if length > 3 else "--"
        )
        key = f"{header}/{length}/{command}"
        counts = self.packet_types.get(key)
        if counts is None:
            if len(self.packet_types) >= 200:
                key = "other"
                counts = self.packet_types.setdefault(
                    key, {"seen": 0, "bad_checksum": 0, "handled": 0, "ignored": 0}
                )
            else:
                counts = self.packet_types[key] = {
                    "seen": 0, "bad_checksum": 0, "handled": 0, "ignored": 0
                }
        counts["seen"] += 1
        if not checksum_valid:
            counts["bad_checksum"] += 1
        elif handled:
            counts["handled"] += 1
        else:
            counts["ignored"] += 1
        self.recent_packets.append(
            {
                "time": datetime.now().isoformat(timespec="seconds"),
                "hex": packet.hex(" "),
                "checksum_ok": checksum_valid,
                "handled": handled,
            }
        )

    def diagnostics_snapshot(self) -> dict:
        """진단과 문제 신고용 상태 / State for diagnostics and problem reports."""
        return {
            "kind": "rs485",
            "gateway_type": self.gateway_type,
            "room_to_command": self.room_to_command,
            "connected": self.is_alive,
            "reconnect_attempts": getattr(self.connection, "reconnect_attempts", None),
            "queue_size": len(self.queue.queue),
            "heating_summary": self.heating_summary,
            "heating_info": self.heating_info,
            "packets_total": self.packets_total,
            "packet_types": dict(self.packet_types),
            "skipped_headers": dict(getattr(self.connection, "skipped_headers", None) or {}),
            "recent_packets": list(self.recent_packets),
            "special_function": self.special_function,
        }
    
    async def handle_packet_queue(self, queue: dict):
        """Handle a packet from the queue"""
        await self.send_packet_queue(queue)
        acknowledgment = queue["acknowledgment"]
        send_retry = queue["send_retry"]
        max_retry = self.entry.options.get("max_send_retry", DEFAULT_MAX_SEND_RETRY)

        if acknowledgment:
            LOGGER.info(
                "%s: Success (ACK: %s, Attempts: %d)",
                queue["device_type"], acknowledgment.hex(), queue["send_retry"]
            )
            await self.queue.delete(queue)
            self._settle(queue, True)
        elif send_retry > max_retry:
            LOGGER.warning(
                "%s: Failed after %d attempts, no ACK (room %s, value %r, packet %s)",
                queue["device_type"], max_retry, queue["room_id"], queue["value"],
                queue["command_packet"].hex() if queue["command_packet"] else None,
            )
            await self.queue.delete(queue)
            self._settle(queue, False)

    @staticmethod
    def _settle(queue: dict, ok: bool) -> None:
        """기다리는 쪽에 결과를 알려요 / Tell a waiting sender the outcome."""
        done = queue.get("done")
        if done is not None and not done.done():
            done.set_result(ok)

    async def process_incoming_data(self):
        """Process incoming data"""
        while True:
            if not self.is_alive:
                # 예전에는 여기서 잠만 자고 다시 연결하지 않아서, 한 번 실패한
                # 연결은 HA 를 다시 시작할 때까지 죽어 있었습니다 (laz- 의 포크).
                # reconnect() 가 대기 시간을 지킵니다.
                # This used to only sleep, so a failed reconnect stayed dead
                # until HA restarted (found in laz-'s fork). reconnect()
                # keeps the backoff.
                try:
                    await self.connection.reconnect()
                except Exception as ex:  # noqa: BLE001
                    LOGGER.error(f"Reconnect failed: {ex!r}")
                await asyncio.sleep(1)
                continue

            try:
                received_data = await self.receive_data()
                if not received_data:
                    await asyncio.sleep(0.1)
                    continue

                checksum_valid = self.verify_checksum(received_data)
                self.log_packet_viewer(received_data, checksum_valid)

                handled = False
                if checksum_valid:
                    handled = self.handle_device_packet(received_data)

                    if await self.queue.size() > 0:
                        queue_item = await self.queue.get()
                        self.validate_response(received_data, queue_item)
                self.note_packet(received_data, checksum_valid, handled)
            except Exception as ex:
                LOGGER.error(f"Failed to process incoming data: {ex}", exc_info=True)

    def log_packet_viewer(self, data: bytes, checksum_valid: bool):
        """Log packet data for debugging"""
        if self.entry.options.get("packet_viewer", DEFAULT_PACKET_VIEWER):
            checksum_status = "valid" if checksum_valid else "invalid"
            formatted_data = ' '.join(f'{byte:02X}' for byte in data)
            LOGGER.debug("Packet viewer - Data: %s | Checksum: %s", formatted_data, checksum_status)

    async def process_queue_data(self):
        """Process data in the queue"""
        while True:
            try:
                if await self.queue.size() > 0:
                    queue_item = await self.queue.get()
                    await self.handle_packet_queue(queue_item)
                else:
                    await asyncio.sleep(0.1)
            except Exception as ex:
                LOGGER.error(f"Failed to process task queue: {ex}", exc_info=True)
