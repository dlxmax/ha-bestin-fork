import logging

from typing import Callable, Any, Set
from dataclasses import dataclass, field

from homeassistant.const import Platform

DOMAIN = "bestin"
NAME = "BESTIN"

PLATFORMS: list[Platform] = [
    Platform.ALARM_CONTROL_PANEL,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CLIMATE,
    Platform.COVER,
    Platform.EVENT,
    Platform.FAN,
    Platform.LIGHT,
    Platform.LOCK,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TEXT,
    Platform.TIME,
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
# 읽기에 실패하면 이만큼 뒤에 한 번 더 읽어요 (단지 서버).
# A failed read is retried once after this long (complex server).
FEATURE_STATUS_RETRY_SECONDS = 60
# 토큰 갱신이 두 번 이상 실패하면 이 간격으로 다시 해요.
# After the first retry, a failed token refresh is tried again this often.
SESSION_REFRESH_RETRY_SECONDS = 300
# 한 번도 읽힌 적 없는 읽기가 이만큼 연달아 실패하면 한 시간에 한 번만 읽어요
# (iPark 앱 방식의 ABSENT_CLASS 와 같아요). 한 번이라도 읽힌 적 있으면 줄이지
# 않아요.
# A read that has never worked and fails this many times in a row drops to
# once an hour (like ABSENT_CLASS on the iPark app route). A read that has
# worked before is never slowed down.
READ_BACKOFF_THRESHOLD = 5
READ_BACKOFF_SECONDS = 3600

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

# 아이디/비밀번호 로그인 (앱의 "v20plus", v2_account.py). 토큰은 60분짜리라
# 만료 전에 새로 받아요.
# ID and password login (the app's "v20plus", v2_account.py). Tokens last
# 60 minutes, so renew before they expire.
V2_ACCOUNT_TOKEN_PATH = "/v2/api/token"
V2_ACCOUNT_REFRESH_MINUTES = 50
CONF_V2_ACCOUNT_URL = "v2_account_url"
CONF_V2_ACCOUNT_ID = "v2_account_id"
CONF_V2_ACCOUNT_PASSWORD = "v2_account_password"

# 단지가 쓰는 부가 기능 (refs/site 의 additional). 공식 앱은 "elevator" 가 있으면
# 엘리베이터 호출을, "onepass" 가 있으면 공동현관 문열기를 보여줘요.
# Extra features the complex offers (refs/site "additional"). The official
# app shows elevator calls for "elevator" and lobby doors for "onepass".
V2_SITE_PATH = "/v2/api/refs/site"
V2_LOBBY_DOORS_PATH = "/v2/api/onepass/doors"
V2_LOBBY_APP_NAME = "스마트홈2.0"

# 차량 입출차 기록 (공식 앱의 입출차 조회). 최신 기록부터 와요. car_mode 는 앱의
# 표와 같아요: 1 입차, 2 출차, 3 주차.
# Car entry records (the official app's car history), newest first. car_mode
# follows the app's table: 1 entered, 2 exited, 3 parked.
V2_CARS_PATH = "/v2/api/cars"
V2_CAR_EVENTS: dict[str, str] = {"1": "entered", "2": "exited", "3": "parked"}
# 기록마다 내는 버스 이벤트. 로그북은 이것으로 차량 번호와 서버 시각을 보여 줘요.
# The bus event per record; the logbook uses it to show the plate and server time.
EVENT_BESTIN_CAR = "bestin_car"
# 옵션: 끄기, 정기 조회와 함께 (기본), 2분마다 (자동화용).
# Option: off, with the regular update (default), every 2 minutes (automations).
CONF_CAR_POLL = "car_poll"
CAR_POLL_OFF = "off"
CAR_POLL_REGULAR = "regular"
CAR_POLL_FAST = "fast"
CAR_POLL_MODES: tuple[str, ...] = (CAR_POLL_OFF, CAR_POLL_REGULAR, CAR_POLL_FAST)
DEFAULT_CAR_POLL = CAR_POLL_REGULAR
# 에너지 읽기: 매시 10분 (기본) 이나 하루 한 번 0시 10분. 하루 한 번이면 값이
# 전날 읽은 것과 같을 때 (서버가 아직 안 올림) 한 시간 뒤 다시 읽어요.
# Energy reads: at 10 past every hour (default), or once a day at 00:10. Once
# a day, a reply the same as the previous read (the server hasn't posted yet)
# is read again an hour later, up to ENERGY_DAILY_RETRIES times.
CONF_ENERGY_READS = "energy_reads"
ENERGY_READS_HOURLY = "hourly"
ENERGY_READS_DAILY = "daily"
ENERGY_READS_MODES: tuple[str, ...] = (ENERGY_READS_HOURLY, ENERGY_READS_DAILY)
DEFAULT_ENERGY_READS = ENERGY_READS_HOURLY
ENERGY_DAILY_HOUR = 0
ENERGY_DAILY_RETRIES = 6
CAR_FAST_POLL_SECONDS = 120
# 한 번에 읽는 기록 수. 2분마다면 적게, 정기 조회면 그 사이 기록을 다 받게.
# Records per read: few every 2 minutes, enough to cover a regular interval.
CAR_FAST_LIMIT = 5
CAR_REGULAR_LIMIT = 20

# 에너지 사용량 (공식 앱의 에너지 화면). 이번 달 행 하나만 읽어요. 번호는 앱의
# 순서예요: 01 전기, 02 수도, 03 가스, 04 온수, 05 난방 (06 탄소는 안 써요).
# refs/site 의 site_energy 가 단지에서 쓰는 개수예요 (앱처럼 앞에서부터).
# Energy usage (the official app's energy screen); only the newest month
# is read. Numbers follow the app: 01 electricity, 02 water, 03 gas,
# 04 hot water, 05 heating (06, carbon, is not used). refs/site
# "site_energy" is how many the complex has, counted from the front as
# the app does.
V2_ENERGY_PATH = "/v2/api/meter/monthly/energies?skip=0&limit=1"
V2_ENERGY_KINDS: tuple[str, ...] = ("elec", "water", "gas", "hwater", "heat")
# 하루 단위 행이에요 (새것부터, 달을 넘어가요). 시작할 때 서버에 남은 날을
# 채우고 그 뒤로는 최근 며칠만 읽어요.
# Daily rows, newest first, across months. The first read after a start
# fills in what the server has; later reads take the last few days.
V2_ENERGY_DAILY_PATH = "/v2/api/meter/daily/energies?skip=0&limit={limit}"
V2_ENERGY_DAILY_BACKFILL = 62
V2_ENERGY_DAILY_RECENT = 3
# 같은 평형 평균은 서버가 정수로만 줘요 (단지 평균은 소수 셋째 자리까지).
# 값이 작은 수도·가스·온수·난방은 단지 평균을 쓰고 전기만 같은 평형 평균이에요.
# The server sends the same-size average as whole numbers only (the complex
# average has three decimals). Water, gas, hot water and heating are small, so
# they use the complex average; only electricity shows same-size homes.
V2_ENERGY_COMPLEX_AVG_KINDS: frozenset[str] = frozenset({"water", "gas", "hwater", "heat"})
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
NEW_COVER = "covers"
NEW_FAN = "fans"
NEW_LIGHT = "lights"
NEW_SENSOR = "sensors"
NEW_SWITCH = "switchs"
NEW_BUTTON = "buttons"
NEW_EVENT = "events"
NEW_LOCK = "locks"
NEW_ALARM = "alarm_control_panels"

MAIN_DEVICES: list[str] = [
    "fan",
    "ventil",
    "gas",
    "doorlock",
    "elevator",
    "elevator:up",
    "mode",
]

# 허브 디바이스에 붙는 유형. MAIN_DEVICES 는 unique_id 에도 쓰여서 (해시 접미사 없음)
# 이미 있는 엔티티를 바꾸지 않도록, 나중에 생긴 유형은 여기에만 추가해요.
# Types attached to the hub device. MAIN_DEVICES also shapes unique_ids (no hash
# suffix), so types added later go only here to keep existing unique_ids.
HUB_DEVICE_TYPES: list[str] = [*MAIN_DEVICES]

PLATFORM_SIGNAL_MAP = {
    Platform.BINARY_SENSOR.value: NEW_BINARY_SENSOR,
    Platform.CLIMATE.value: NEW_CLIMATE,
    Platform.COVER.value: NEW_COVER,
    Platform.FAN.value: NEW_FAN,
    Platform.LIGHT.value: NEW_LIGHT,
    Platform.SENSOR.value: NEW_SENSOR,
    Platform.SWITCH.value: NEW_SWITCH,
    Platform.BUTTON.value: NEW_BUTTON,
    Platform.EVENT.value: NEW_EVENT,
    Platform.LOCK.value: NEW_LOCK,
    Platform.ALARM_CONTROL_PANEL.value: NEW_ALARM,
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
    # 누르면 한 번 호출해요 (v1.4.36 까지 스위치). / One call per press
    # (switches up to v1.4.36).
    "elevator": Platform.BUTTON.value,
    "elevator:up": Platform.BUTTON.value,
    # 공동현관 문열기 (스마트홈 2.0). 누르면 한 번 열려요.
    # Lobby door (Smart Home 2.0). Each press opens it once.
    "lobby": Platform.BUTTON.value,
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

# 단지 서버의 도어락은 원격으로 열 수 없어요. 공식 앱도 "보안상의 사유로
# 닫기 기능만 제공됩니다" 라고 해요. 1.0 은 상태만 보여 주는 센서예요.
# The complex server can't open the door lock remotely; the official app says
# "for security reasons only closing is offered". On 1.0 it is a status sensor.
CENTER_PLATFORM_MAP = {
    **DEVICE_PLATFORM_MAP,
    "doorlock": Platform.BINARY_SENSOR.value,
    "mode": Platform.BINARY_SENSOR.value,
    # 차량 입출차 (스마트홈 2.0). 새 기록마다 이벤트 하나예요.
    # Car entries (Smart Home 2.0): one event per new record.
    "car": Platform.EVENT.value,
}

# 2.0 은 앱처럼 도어락을 잠그고 외출방범을 켤 수 있어요. 그래서 상태와
# 동작을 한 엔티티에 둬요: 도어락은 lock (잠그기만), 외출방범은
# alarm_control_panel (외출 설정만, 해제는 월패드에서).
# 2.0 can lock the door and set away mode, as the app does, so status and
# action share one entity: the door lock is a lock (lock only) and away mode
# an alarm_control_panel (arm away only; disarming is done at the wallpad).
CENTER_V2_PLATFORM_MAP = {
    **CENTER_PLATFORM_MAP,
    "doorlock": Platform.LOCK.value,
    "mode": Platform.ALARM_CONTROL_PANEL.value,
}

# 베스틴 3.0 (아이파크홈 앱). 2.0 과 같은 기기에 시스템 에어컨과 하이브리드
# 쿡탑이 더해져요. 외출 모드는 앱에도 설정 호출이 없어서 상태만 보여요.
# BESTIN 3.0 (the 아이파크홈 app): the 2.0 devices plus the system AC and the
# hybrid cooktop. Neither 3.0 app has a call that sets away mode, so it is a
# status sensor.
UNITE3_VERSION = "BESTIN 3.0"
UNITE3_PLATFORM_MAP = {
    **CENTER_V2_PLATFORM_MAP,
    "mode": Platform.BINARY_SENSOR.value,
    "sysaircon": Platform.CLIMATE.value,
    "hybridcooktop": Platform.SWITCH.value,
    # Each outlet's watts, from the outlet reads (MQTT sends on/off only).
    "electric:powercons": Platform.SENSOR.value,
    # iPark curtains (UNI2302) and the louver (UNI2301, read only).
    "curtain2": Platform.COVER.value,
    "louver": Platform.COVER.value,
    # Multi-room ventilation (UNI2020): the system is a fan, each room a switch.
    "multivent": Platform.FAN.value,
    "multivent:room": Platform.SWITCH.value,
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
    "livinglight": "Lights",
    "light": "Lights",
    "smartlight": "Lights",
    "electric": "Outlets",
    "outlet": "Outlets",
    # 앱의 난방 화면 / The app's 난방 (heating) page. Cooling is a separate
    # aircon device in the app, so these only ever heat.
    "temper": "Heating",
    "thermostat": "Heating",
    "gas": "Gas Valve",
    "hybridcooktop": "Cooktop Gas Valve",
    "sysaircon": "Air Conditioner",
    "fan": "Ventilation",
    "ventil": "Ventilation",
    "multivent": "Room Ventilation",
    "curtain2": "Curtains",
    "louver": "Louver",
    "mode": "Away Mode",
    "doorlock": "Door Lock",
    "cutoff": "Standby Cut-off",
    # RS-485 난방 컨트롤러 / The RS-485 heating controller (bus 0x28).
    "heating": "Heating Controller",
    "energy": "Energy",
    "elevator": "Elevator",
    "lobby": "Lobby Doors",
    "car": "Parking",
}

# 엔티티 이름을 따로 정하는 하위 유형 / Sub-types with their own entity name.
# 난방 컨트롤러의 외기 온도는 센서가 아니에요: 단지 서버의 날씨 기온을 월패드가
# 30분마다 넘겨주고 컨트롤러가 되돌려 주는 값이에요.
# The heating controller's outside temperature is not a sensor: it is the
# complex server's weather temperature, handed over by the wallpad every 30
# minutes and echoed back by the controller.
ENTITY_NAMES: dict[str, str] = {
    "heating:outsidetemp": "Weather outside temperature",
    "multivent": "System",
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
# household reading, "avg_*" is the complex-wide neighbor average. Smart Home
# 2.0 relabels the whole-complex kinds "complex avg" (center.py).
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
    "today_elec":  "Electricity today",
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
