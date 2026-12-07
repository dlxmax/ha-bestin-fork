import logging

from typing import Callable, Any, Set
from dataclasses import dataclass, field

from homeassistant.const import Platform

DOMAIN = "bestin"
NAME = "BESTIN"
VERSION = "1.4.36"

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.CLIMATE,
    Platform.FAN,
    Platform.LIGHT,
    Platform.SENSOR,
    Platform.SWITCH,
]

LOGGER = logging.getLogger(__package__)

CONF_VERSION = "version"
CONF_VERSION_1 = "version1.0"
CONF_VERSION_2 = "version2.0"
CONF_SESSION = "session"

DEFAULT_PORT = 8899
DEFAULT_MAX_SEND_RETRY = 10
DEFAULT_PACKET_VIEWER = False

DEFAULT_SCAN_INTERVAL = 30

SMART_HOME_1 = "Smart Home 1.0"
SMART_HOME_2 = "Smart Home 2.0"

# 공식 앱(com.mobiletalk.valley 1.5.4)과 같은 방식으로 로그인해요. 2026-11-17 부터
# 로그인은 200 인데 단지 서버가 그 토큰을 401 로 거절해요. 앱은 X-API-KEY 와 본문
# "V2" 를 보내는데, 예전 로그인은 둘 다 보내지 않았어요 (#11, #12).
# Log in the way the official app (com.mobiletalk.valley 1.5.4) does. Since
# 2026-11-17 the login returns 200 but the complex server refuses its token
# with 401. The app sends X-API-KEY and the body "V2"; our old login sent
# neither (#11, #12).
V2_CENTER_URL = "https://center.hdc-smart.com"
V2_LOGIN_URL = f"{V2_CENTER_URL}/v3/auth/login"

# 새 기기(UUID) 등록. 공식 앱과 같은 순서예요: 단지 목록(valley) → 등록
# (registration, 월패드에 6자리 번호가 떠요) → 확인(verify). 세 곳 모두 X-API-KEY 가
# 있어야 해요. valley 가 키 없이 401 인 걸 2026-12-07 에 알았어요 (#26). 로그인이
# 키를 요구하기 시작한 2026-11-17 무렵(#11, #12)과 같은 변경일 가능성이 커요.
# Registering a new device (UUID), in the official app's order: complex list
# (valley), then registration (the wallpad shows a 6-digit code), then verify.
# All three need X-API-KEY. Valley answering 401 without it was found on
# 2026-12-07 (#26), most likely the same change that made login need the key
# around 2026-11-17 (#11, #12).
V2_VALLEY_URL = f"{V2_CENTER_URL}/v3/auth/valley"
V2_REGISTRATION_URL = f"{V2_CENTER_URL}/v3/auth/registration"
V2_VERIFY_URL = f"{V2_CENTER_URL}/v3/auth/verify"
V2_DEVICE_ALIAS = "Home Assistant"
V2_LOGIN_BODY = "V2"
V2_API_KEY = (
    "ZXlKaGJHY2lPaUpJVXpJMU5pSXNJblI1Y0NJNklrcFhWQ0o5LmV5SnpaV055WlhRaU9pSXhNak0w"
    "TlRZM09Ea3dJaXdpYm1GdFpTSTZJbk50WVhKMGFHOXRaU0o5Ljk5YjBNYWtXUkNaSzhhVExkOW1X"
    "OFlXanR5VnNpd2k5NmNlWjNkYzZzWFk"
)

# 단지 서버(ksc.hdc-smart.com)의 nginx 는 짧은 "Mozilla/5.0" UA 로 온 /v2/api
# 요청을 401 로 막아요. 공식 앱 WebView 처럼 실제 브라우저 UA 를 보내요 (#11).
# The complex server's nginx (ksc.hdc-smart.com) answers 401 to /v2/api
# requests with the short "Mozilla/5.0" UA. Send a real browser UA like the
# official app's WebView (#11).
V2_USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 14; K) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/139.0.0.0 Mobile Safari/537.36"
)

SPEED_INT_LOW = 1
SPEED_INT_MEDIUM = 2
SPEED_INT_HIGH = 3

SPEED_STR_LOW = "low"
SPEED_STR_MEDIUM = "mid"
SPEED_STR_HIGH = "high"

PRESET_NONE = "none"
PRESET_NV = "natural_ventilation"

BRAND_PREFIX = "bestin"

NEW_BINARY_SENSOR = "binary_sensors"
NEW_CLIMATE = "climates"
NEW_FAN = "fans"
NEW_LIGHT = "lights"
NEW_SENSOR = "sensors"
NEW_SWITCH = "switchs"

MAIN_DEVICES: list[str] = [
    "fan",
    "ventil",
    "elevator:direction",
    "elevator:floor",
    "gas",
    "doorlock",
    "elevator",
    "elevator:up",
    "mode",
]

PLATFORM_SIGNAL_MAP = {
    Platform.BINARY_SENSOR.value: NEW_BINARY_SENSOR,
    Platform.CLIMATE.value: NEW_CLIMATE,
    Platform.FAN.value: NEW_FAN,
    Platform.LIGHT.value: NEW_LIGHT,
    Platform.SENSOR.value: NEW_SENSOR,
    Platform.SWITCH.value: NEW_SWITCH,
}

DEVICE_PLATFORM_MAP = {
    "temper": Platform.CLIMATE.value,
    "thermostat": Platform.CLIMATE.value,
    "fan": Platform.FAN.value,
    "ventil": Platform.FAN.value,
    "light": Platform.LIGHT.value,
    "light:dcvalue": Platform.SENSOR.value,
    "smartlight": Platform.LIGHT.value,
    "livinglight": Platform.LIGHT.value,
    "outlet": Platform.SWITCH.value,
    "outlet:cutvalue": Platform.SENSOR.value,
    "outlet:standbycut": Platform.SWITCH.value,
    "outlet:powercons": Platform.SENSOR.value,
    "energy": Platform.SENSOR.value,
    "doorlock": Platform.SWITCH.value,
    # standby-power cut-off units on the energy bus (0x41–0x43).
    "cutoff": Platform.BINARY_SENSOR.value,
    "cutoff:mode": Platform.BINARY_SENSOR.value,
    "cutoff:cut": Platform.BINARY_SENSOR.value,
    "cutoff:cutvalue": Platform.BINARY_SENSOR.value,
    "cutoff:overload": Platform.BINARY_SENSOR.value,
    # outside temperature and AI mode the heating controller reports (0x42 request / 0xC2 reply).
    "heating": Platform.SENSOR.value,
    "heating:outsidetemp": Platform.SENSOR.value,
    "elevator": Platform.SWITCH.value,
    "elevator:up": Platform.SWITCH.value,
    "elevator:direction": Platform.SENSOR.value,
    "elevator:floor": Platform.SENSOR.value,
    # 외출(away) 모드 — iparkapp 게이트웨이에서만 노출됨.  서버는 "normal" /
    # "unoccupied" 두 상태를 ``remote_access_mode`` 로 보고하며, 활성화 명령
    # ``unoccupied`` 만 받습니다 (해제는 키패드의 비밀번호 입력이 필요한
    # 보안 모델). v1.4.6: 읽기 전용 binary_sensor 로 노출. arm 버튼은 v1.4.7
    # 이후 별도 platform 추가 검토 예정.
    # iparkapp-only away/alarm-arm state. Server reports "normal" or
    # "unoccupied" via ``remote_access_mode`` and accepts only the arm
    # command — disarming requires the keypad passcode by design. Exposed
    # read-only here; a separate arm button is on the v1.4.7+ shortlist.
    "mode": Platform.BINARY_SENSOR.value,
    "electric": Platform.SWITCH.value,
    "electric:standbycut": Platform.SWITCH.value,
    "gas": Platform.SWITCH.value,
    # 'heatsource' (unit_cnt 를 초과해 응답되던 추가 난방 온도 값) 는 v1.4.11
    # 에서 완전히 제거되었습니다 — 아래 ENERGY_FRIENDLY_LABELS 주석 참고.
    # 'heatsource' (the extra heat reading the wallpad reports past
    # ``status_map.unit_cnt``) was dropped entirely in v1.4.11 — see the
    # ENERGY_FRIENDLY_LABELS comment below for why.
}

# iPark 앱에는 도어락 제어 경로가 없으므로 이 게이트웨이에서만 읽기 전용입니다.
# RS-485 와 클라우드는 포크 이전과 같이 switch 입니다.
# The iPark app has no door lock control endpoint, so the door lock is read-only
# on that gateway only. RS-485 and cloud keep the pre-fork switch.
IPARKAPP_PLATFORM_MAP = {
    **DEVICE_PLATFORM_MAP,
    "doorlock": Platform.BINARY_SENSOR.value,
}

# 친근한 표시명 — Friendly display names for HA entities. The internal
# device_type strings (e.g. ``livinglight``, ``temper``) stay stable so that
# device-registry identifiers and unique_ids do not drift across versions;
# this map is consulted only for what HA shows on screen.
FRIENDLY_TYPE_NAMES: dict[str, str] = {
    "livinglight": "Light",
    "light": "Light",
    "smartlight": "Light",
    "electric": "Outlet",
    "outlet": "Outlet",
    "temper": "Thermostats",
    "thermostat": "Thermostats",
    "gas": "Gas Valve",
    "fan": "Ventilation",
    "ventil": "Ventilation",
    "mode": "Away Mode",
    "doorlock": "Door Lock",
    "cutoff": "Standby Cut-off",
    "heating": "Heating",
    "energy": "Energy",
    "elevator": "Elevator",
}

# 엔티티 표시명 단순화 — v1.4.3.
# Per-entity name simplification rules used by iparkapp.py's _initial_device.
# Single-room types: device_room is always "1" (e.g. living-room lights, the
# household-wide energy meters), so prepending it to the entity name is noise.
SINGLE_ROOM_TYPES: set[str] = {"livinglight", "energy", "smartlight"}
# Single-channel types: sub_id is always "1" (or duplicates device_room), so
# the trailing index is noise too.
SINGLE_CHANNEL_TYPES: set[str] = {"doorlock", "gas", "fan", "ventil"}

# 친근한 에너지 라벨 — Friendly per-sub_id labels for BESTIN Energy entities.
# The raw sub_ids ("avg_elec", "mine_gas", "hwater" ...) come straight from
# the iparkapp REST payload and are cryptic in HA. Two axes: "mine_*" is the
# household reading, "avg_*" is the complex-wide neighbor average.
#
# v1.4.11 — 라벨을 '항목 우선' 형태로 바꿉니다. HA 디바이스 카드는 엔티티를
# 이름순으로 정렬하므로, 이전의 "Neighbor avg ..." 접두사 방식은 우리 집
# 사용량 5개와 이웃 평균 5개가 목록 양쪽 끝으로 갈라져 비교가 어려웠습니다.
# 항목명을 앞에 두면 ("Gas" / "Gas (neighbor avg)") 정렬만으로 두 값이 항상
# 나란히 붙습니다.
#
# v1.4.11 — commodity-first labels. HA sorts a device card's entities by
# name, so the old "Neighbor avg <x>" prefix scattered the five household
# readings and the five neighbor averages to opposite ends of the list, which
# is exactly the pair you want to read side by side. Leading with the
# commodity ("Gas" / "Gas (neighbor avg)") makes each pair sort adjacently.
#
# 'heat_supply' 는 v1.4.11 에서 제거되었습니다. unit_cnt 를 초과해 응답되던
# 이 값은 의미가 확인된 적이 없고 (지역난방 공급 온도로 추정만 했습니다),
# 실사용 기기에서 63 °C 에 고정된 채 전혀 변하지 않는 것이 확인되었습니다.
# 'heat_supply' was removed in v1.4.11. It was only ever a guess at what the
# wallpad reports past ``status_map.unit_cnt`` (a district-heating supply
# temperature was the working hypothesis), and on real hardware it sits
# pinned at a constant 63 °C — a fixed number dressed up as a sensor.
ENERGY_FRIENDLY_LABELS: dict[str, str] = {
    "mine_elec":   "Electricity",
    "avg_elec":    "Electricity (neighbor avg)",
    "mine_gas":    "Gas",
    "avg_gas":     "Gas (neighbor avg)",
    "mine_heat":   "Heating",
    "avg_heat":    "Heating (neighbor avg)",
    # 'Cold water' — 'Water' 로만 두면 'Hot water' 와 짝이 맞지 않아 어느 쪽이
    # 어느 계량기인지 한눈에 들어오지 않습니다.
    # 'Cold water' rather than plain 'Water': paired against 'Hot water', the
    # bare noun reads as a total rather than the other half of the pair.
    "mine_hwater": "Hot water",
    "avg_hwater":  "Hot water (neighbor avg)",
    "mine_water":  "Cold water",
    "avg_water":   "Cold water (neighbor avg)",
}


@dataclass
class DeviceInfo:
    """Represents information about a device."""
    device_type: str
    name: str
    room: str
    state: Any
    device_id: str

@dataclass
class DeviceProfile:
    """Manages device profiles, including callbacks and command handling."""
    enqueue_command: Callable[..., None]
    domain: str
    unique_id: str
    info: DeviceInfo
    callbacks: Set[Callable[..., None]] = field(default_factory=set)

    def add_callback(self, callback: Callable[..., None]) -> None:
        """Adds a callback to the set of callbacks."""
        self.callbacks.add(callback)

    def remove_callback(self, callback: Callable[..., None]) -> None:
        """Removes a callback from the set of callbacks."""
        self.callbacks.discard(callback)
    
    def update_callbacks(self) -> None:
        """Calls all registered callbacks."""
        for callback in self.callbacks:
            assert callable(callback), "Callback should be callable"
            callback()
