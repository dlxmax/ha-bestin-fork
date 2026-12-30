"""iPark 스마트홈 앱 — Constants and device-class table.

iPark Smarthome App method talks to a per-complex central PHP server (e.g.
``203.0.113.10``) the way the official Android WebView app does. See
``temp/PROTOCOL_FINDINGS.md`` (gitignored) for the reverse-engineered details.

이 모듈은 신규 'iPark 스마트홈 앱' 연동을 위한 상수와 장치 클래스 표를 정의합니다.
This module declares the constants and the device-class table used by the
new "iPark Smarthome App" gateway.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .duty_cycle import (
    SETBACK_DEFAULT_END,
    SETBACK_DEFAULT_PULSES,
    SETBACK_DEFAULT_START,
    NightSetback,
    SlabUpkeep,
)


# 단지(아파트) 디렉터리 — Complex (apartment) directory
DIRECTORY_URL = "http://www.i-parklife.com/service/getSiteIPARKList.php?is_utf=1"

# 신규 연동 식별자 — Identifier for the new gateway type
GATEWAY_TYPE_IPARKAPP = "iparkapp"
SMART_HOME_APP = "iPark 스마트홈 앱 / iPark Smarthome App"

# config_entry.data 에 저장될 키 — Keys persisted into ``ConfigEntry.data``
CONF_IPARKAPP_SITE = "iparkapp_site"
CONF_IPARKAPP_USERNAME = "iparkapp_username"
CONF_IPARKAPP_PASSWORD = "iparkapp_password"
# CONF_IPARKAPP_SITE 값은 dict 형태로 저장되며 다음 필드를 포함합니다.
# The ``iparkapp_site`` value is stored as a dict with the following fields,
# matching the upstream directory schema (with normalised key names):
#
#   {
#     "sitecode":   "0001",            # SITECODE
#     "sitename":   "서울 예시",       # SITENAME (human-readable)
#     "ip":         "203.0.113.10",  # NETW_ADDR
#     "weather":    "1100000000",      # SITEWEATHER (passed to login)
#     "lat":        "127.1187887",     # LAT field as-returned by directory
#     "lng":        "37.6629579",      # LNG field as-returned by directory
#   }
#
# 디렉터리에서 일부 단지의 LAT/LNG 필드가 서로 뒤바뀌어 있는 것이 확인되었습니다.
# 앱처럼 그대로 전송합니다.
# Note: some directory entries have LAT/LNG fields swapped. We pass them
# through verbatim to match the official app's behaviour.


# 서버 엔드포인트 — Server endpoints (relative to ``http://{IP}/``)
LOGIN_LANDING_PATH = "/webapp/login_chk_webapp.php"
LOGIN_DATA_PATH = "/webapp/data/getLoginWebApp.php"
INDEX_PATH = "/webapp/index.php"
DEVICE_PATH = "/webapp/data/getHomeDevice.php"
HEAT_PATH = "/webapp/data/getHomeDevice_heat.php"
ENERGY_PATH_TEMPLATE = "/webapp/data/getEnergyAvr_monthly_{kind}.php"

# AJAX 요청 헤더 (반드시 필요) — Required AJAX headers.
# 'X-Requested-With' 헤더가 없으면 서버는 즉시 'timeout' 더미 응답을 반환합니다.
# Without ``X-Requested-With: XMLHttpRequest`` the server short-circuits every
# device call with a stub ``result="timeout"`` response. Mandatory.
AJAX_HEADERS = {
    "X-Requested-With": "XMLHttpRequest",
    "Accept": "application/json, text/javascript, */*; q=0.01",
}

# 모바일 브라우저 User-Agent (앱 WebView 흉내) — Mobile UA mimicking the WebView.
USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Version/4.0 Chrome/110.0.0.0 Mobile Safari/537.36"
)

# 서버 result 값 — Server result vocabulary returned in <service result="...">.
RESULT_OK = "ok"
RESULT_ERRORS_RETRYABLE = ("timeout", "connect_fail", "send_fail", "recv_fail")
RESULT_ERRORS_FATAL = ("deny", "fail")


# 기본 폴링 간격(초): 조명·환기·외출·도어락. 옵션에서 바꿀 수 있습니다.
# v1.4.15 에서 30초에서 60초로 늘렸습니다. HA 에서 한 조작은 바로 반영되고,
# 폴링은 월패드에서 직접 바꾼 상태를 따라잡는 용도일 뿐입니다.
# Default device poll interval (seconds) for lights, ventilation, away mode
# and the door lock; override in the integration options. Raised from 30 to
# 60 in v1.4.15: changes made from HA show at once, so the poll only has to
# catch changes made at the wallpad.
DEFAULT_POLL_INTERVAL = 60

# 난방(온도조절기) 폴링 간격(초). 실내 온도는 천천히 변하고, 듀티 사이클
# 제어 주기도 10~30분이라 5분이면 충분합니다.
# Thermostat poll interval (seconds). Room temperatures move slowly and the
# duty-cycle controller works in 10 to 30 minute cycles, so 5 minutes is
# plenty.
THERMOSTAT_POLL_SECONDS = 300

# 모든 방의 난방이 꺼져 있을 때의 폴링 간격(초). 여름처럼 난방수가 공급되지
# 않는 철에는 대부분 이 간격으로 돕니다. HA 에서 난방을 켜면 바로 5분 간격으로
# 돌아가고, 월패드에서 켠 경우에는 다음 폴링(최대 30분 뒤)에 알아챕니다.
# Thermostat poll interval (seconds) while every room is off, which is most
# of the year when the building isn't supplying heating water. Turning a room
# on from HA switches straight back to 5 minutes; a room turned on at the
# wallpad is noticed on the next poll, at most 30 minutes later.
THERMOSTAT_IDLE_POLL_SECONDS = 1800

# 스마트홈 2.0 의 기본 조회 간격 (분). 요청이 너무 많으면 서버 관리자가
# 계정을 차단할 수 있어서 30분에서 늘렸어요.
# Smart Home 2.0's default update interval in minutes, up from 30: too many
# requests can get an account blocked by the server's administrators.
DEFAULT_V2_SCAN_INTERVAL = 60

# 2.0 옵션: 자주 읽을 기기 (읽기 키 목록) 와 그 간격 (분). 나머지는 조회
# 간격대로, 온도조절기는 30분마다 읽어요.
# 2.0 option: devices to read often (a list of read keys) and how often, in
# minutes. Everything else follows the update interval; thermostats are read
# every 30 min.
CONF_FREQUENT_READS = "frequent_reads"
# 2.0 옵션: 읽지 않을 기기 (읽기 키 목록). 시작할 때도 읽지 않고, 자주 읽기에
# 같이 골라도 이쪽이 이겨요. 응답하지 않아 엔티티가 없는 기기(예: 가스)도 끌 수 있어요.
# 2.0 option: devices never to read (a list of read keys), not even at
# startup; it wins over frequent reads. Works for a device that never answers
# and so has no entity to disable (such as gas).
CONF_SKIP_READS = "skip_reads"
CONF_FREQUENT_MINUTES = "frequent_minutes"
DEFAULT_FREQUENT_MINUTES = 5
FREQUENT_MINUTES_RANGE = (5, 60)

# 세션 갱신 간격 — Session refresh interval (minutes). Matches v1 cadence.
DEFAULT_SESSION_REFRESH_MINUTES = 15

# 에너지 폴링 시각: 매시 이 분에 한 번. 단지 서버가 매시 7분쯤 값을 올립니다.
# Energy readings are fetched once an hour at this minute past the hour. The
# complex server posts new values about 7 minutes past.
ENERGY_POLL_MINUTE = 10

# 객실 탐색 범위 — Probe range when discovering room-scoped devices.
ROOM_PROBE_RANGE = range(1, 7)

# 객실별 온도계 옵션 키 접두어. 키는 ``room_temp_sensor_<방 번호>`` 이고 값은 HA
# 센서 entity_id 예요. 온도조절기 기기 페이지의 선택 엔티티가 저장해요.
# Options key prefix for a room's thermometer. Keys are
# ``room_temp_sensor_<room number>``; values are HA sensor entity_ids. The
# select entity on the thermostat device page saves it.
CONF_ROOM_TEMP_SENSOR_PREFIX = "room_temp_sensor_"


def room_temp_sensor_key(room: int) -> str:
    """객실 센서 옵션 키: Options key for a room's temperature sensor."""
    return f"{CONF_ROOM_TEMP_SENSOR_PREFIX}{room}"


# 듀티 사이클 펄스 순서 옵션 키. "5,3,4,2,1" 처럼 방 번호를 적으면 그 방들은
# 겹치지 않고 그 순서대로 이어서 펄스해요. 비우면 방마다 따로 돌아요.
# Options key for the duty-cycle pulse order: room numbers such as
# "5,3,4,2,1" pulse back to back in that order, never together. Empty means
# every room runs on its own timer.
CONF_DUTY_PULSE_ORDER = "duty_pulse_order"

# 방별 밸브 열림 시간 (분) 옵션 키 접두어. 온도조절기 기기 페이지의 숫자
# 엔티티가 저장해요. 없으면 기본값이에요.
# Options key prefix for a room's valve open time in minutes. The number
# entity on the thermostat device page saves it; absent means the default.
CONF_VALVE_OPEN_PREFIX = "valve_open_minutes_"

# 기기 페이지 엔티티가 저장하는 키. 옵션 화면에서 저장해도 지워지지 않고,
# 바뀌어도 다시 불러오지 않아요.
# Keys the device page entities save. Saving the options form keeps them,
# and changing them does not reload the integration.
# 야간 setback 옵션 키 (기기 페이지에서 저장). 켬, 시작, 끝, 시간당 최대 펄스.
# Night setback options keys, saved from the device page: on, start, end,
# and the most pulses an hour.
CONF_NIGHT_SETBACK = "night_setback"
CONF_NIGHT_SETBACK_START = "night_setback_start"
CONF_NIGHT_SETBACK_END = "night_setback_end"
CONF_NIGHT_SETBACK_PULSES = "night_setback_pulses"
# 바닥 유지 펄스 옵션 키 (기기 페이지에서 저장). 간격(분, 0 = 끔)과 멈추는
# 목표 초과 온도. Slab upkeep options keys, saved from the device page: the
# interval in minutes (0 = off) and how far above target it stops.
CONF_SLAB_UPKEEP_MINUTES = "slab_upkeep_minutes"
CONF_SLAB_UPKEEP_CEILING = "slab_upkeep_ceiling"
# 방별 야간 펄스 옵션 키 접두어 ("house", "off" 또는 횟수) 와 부스트 길이 (분).
# Options key prefix for a room's night pulses ("house", "off" or a count),
# and the boost length in minutes.
CONF_NIGHT_ROOM_PREFIX = "night_setback_room_"
CONF_BOOST_MINUTES = "boost_minutes"
# 듀티 사이클 최소 휴지 (분) 옵션 키 / Options key for the Duty cycle preset's
# minimum rest in minutes.
CONF_DUTY_MIN_REST = "duty_min_rest_minutes"

ROOM_SETTING_PREFIXES = (
    CONF_ROOM_TEMP_SENSOR_PREFIX, CONF_VALVE_OPEN_PREFIX, CONF_NIGHT_SETBACK,
    "slab_upkeep", CONF_BOOST_MINUTES, CONF_DUTY_PULSE_ORDER,
    CONF_DUTY_MIN_REST,
)


def night_room_key(room: int) -> str:
    """방별 야간 펄스 옵션 키 / Options key for a room's night pulses."""
    return f"{CONF_NIGHT_ROOM_PREFIX}{room}"


def room_night_pulses(options: dict[str, Any]) -> dict[int, Any]:
    """옵션에서 방별 야간 펄스 / Per-room night pulses from the options."""
    n = len(CONF_NIGHT_ROOM_PREFIX)
    return {
        int(key[n:]): value
        for key, value in options.items()
        if key.startswith(CONF_NIGHT_ROOM_PREFIX) and key[n:].isdigit()
    }


def valve_open_key(room: int) -> str:
    """방별 밸브 열림 시간 옵션 키 / Options key for a room's valve open time."""
    return f"{CONF_VALVE_OPEN_PREFIX}{room}"


def night_setback_from_options(options: dict[str, Any]) -> NightSetback:
    """옵션에서 야간 setback / The night setback from the options."""
    return NightSetback(
        enabled=bool(options.get(CONF_NIGHT_SETBACK, False)),
        start=NightSetback.parse_time(
            options.get(CONF_NIGHT_SETBACK_START), SETBACK_DEFAULT_START
        ),
        end=NightSetback.parse_time(
            options.get(CONF_NIGHT_SETBACK_END), SETBACK_DEFAULT_END
        ),
        pulses_per_hour=NightSetback.clamp_pulses(
            options.get(CONF_NIGHT_SETBACK_PULSES, SETBACK_DEFAULT_PULSES)
        ),
    )


def slab_upkeep_from_options(options: dict[str, Any]) -> SlabUpkeep:
    """옵션에서 바닥 유지 펄스 / Slab upkeep from the options."""
    return SlabUpkeep(
        minutes=SlabUpkeep.clamp_minutes(options.get(CONF_SLAB_UPKEEP_MINUTES, 0)),
        ceiling_c=SlabUpkeep.clamp_ceiling(options.get(CONF_SLAB_UPKEEP_CEILING)),
    )


def room_valve_open_minutes(options: dict[str, Any]) -> dict[int, Any]:
    """옵션에서 방별 밸브 열림 시간 / Per-room valve open times from the options."""
    return {
        int(key[len(CONF_VALVE_OPEN_PREFIX):]): value
        for key, value in options.items()
        if key.startswith(CONF_VALVE_OPEN_PREFIX)
        and key[len(CONF_VALVE_OPEN_PREFIX):].isdigit()
    }

# 친근한 표시명은 const.py 의 FRIENDLY_TYPE_NAMES 로 통합되었습니다 (v1.4.2).
# 모든 게이트웨이가 동일한 표시명을 공유하며, 표시는 device_info 레벨에서만
# 적용되므로 엔티티 unique_id 와 디바이스 식별자는 변하지 않습니다.
# Friendly display names were consolidated into ``const.FRIENDLY_TYPE_NAMES``
# in v1.4.2 so all three gateway paths share the same labels and the mapping
# is applied only at the device_info level (entity unique_ids and the device
# registry identifiers are unchanged).


# Referer 헤더용 페이지 매핑 — Per-class referer page for AJAX fidelity.
# 앱 WebView 가 항상 이런 페이지에서 fetch 호출을 하므로 동일하게 흉내냅니다.
# The WebView always issues device fetches from these pages; we mirror that.
REFERER_PAGES: dict[str, str] = {
    "livinglight": "/webapp/xml_ctrl_light.php",
    "light": "/webapp/xml_ctrl_M_light_view.php",
    "electric": "/webapp/xml_ctrl_electric_view_new.php",
    "temper": "/webapp/xml_ctrl_heat_view.php",
    "gas": "/webapp/xml_ctrl_gas.php",
    "ventil": "/webapp/xml_ctrl_fan.php",
    "mode": "/webapp/xml_ctrl_goout.php",
    "doorlock": "/webapp/xml_ctrl_door.php",
}


@dataclass(frozen=True)
class DeviceClass:
    """장치 클래스 메타데이터 — Per-device-class metadata.

    Maps a logical device class (e.g. living-room lights) onto the
    server's ``req_name`` plus the URL handler that serves it. Also
    carries the per-class control vocabulary so the client can validate
    outgoing commands cheaply.
    """

    # 내부 식별자 — Internal short name used in logs / device IDs.
    key: str
    # 서버 ``req_name`` — exact value sent in the URL.
    req_name: str
    # PHP handler path on the server.
    path: str
    # 객실별 (room-scoped) ?
    room_scoped: bool = False
    # 'switch{N}' / 'gas1' / 'ventil' / 'null' / 'room{N}' / None
    unit_pattern: str | None = None
    # 제어 동사 어휘 — Allowed control verbs. ``None`` means status-only.
    control_actions: tuple[str, ...] | None = None


# 장치 클래스 테이블 — Device-class table used by the client to drive
# both status polling and control dispatch.
DEVICE_CLASSES: dict[str, DeviceClass] = {
    "livinglight": DeviceClass(
        key="livinglight",
        req_name="remote_access_livinglight",
        path=DEVICE_PATH,
        room_scoped=False,
        unit_pattern="switch{n}",
        control_actions=("on", "off"),
    ),
    "light": DeviceClass(
        key="light",
        req_name="remote_access_light",
        path=DEVICE_PATH,
        room_scoped=True,
        unit_pattern="switch{n}",
        control_actions=("on", "off"),
    ),
    "electric": DeviceClass(
        key="electric",
        req_name="remote_access_electric",
        path=DEVICE_PATH,
        room_scoped=True,
        unit_pattern="switch{n}",
        control_actions=("on", "off", "set", "unset"),
    ),
    "temper": DeviceClass(
        key="temper",
        req_name="remote_access_temper",
        path=HEAT_PATH,  # 별도 핸들러 사용 — separate PHP handler
        room_scoped=False,  # room comes via unit_num pattern instead
        unit_pattern="room{n}",
        control_actions=("on", "off"),  # appended as "{verb}/{temperature}"
    ),
    "gas": DeviceClass(
        key="gas",
        req_name="remote_access_gas",
        path=DEVICE_PATH,
        room_scoped=False,
        unit_pattern="gas1",
        control_actions=("close",),  # 가스밸브는 닫기 전용 — close only
    ),
    "ventil": DeviceClass(
        key="ventil",
        req_name="remote_access_ventil",
        path=DEVICE_PATH,
        room_scoped=False,
        unit_pattern="ventil",
        control_actions=("on", "off", "low", "mid", "high"),
    ),
    "mode": DeviceClass(
        key="mode",
        req_name="remote_access_mode",
        path=DEVICE_PATH,
        room_scoped=False,
        unit_pattern="null",
        control_actions=("unoccupied",),  # 외출 모드 켜기 전용 — set-only
    ),
    "doorlock": DeviceClass(
        key="doorlock",
        req_name="remote_access_doorlock",
        path=DEVICE_PATH,
        room_scoped=False,
        unit_pattern=None,
        control_actions=None,  # 상태 조회만 — status only
    ),
}


# 에너지 모니터링 카테고리 — Energy monitoring categories.
# Maps the URL ``{kind}`` placeholder onto a stable internal sensor key plus
# bilingual labels. Each ``getEnergyAvr_monthly_{kind}.php`` returns a JSON
# array with two series ("complex average" + "my home") for the last 3 months.
ENERGY_CATEGORIES: dict[str, dict[str, str]] = {
    "Elec":   {"key": "energy_electric",  "ko": "전기",   "en": "Electricity"},
    "Gas":    {"key": "energy_gas",       "ko": "가스",   "en": "Gas"},
    "Heat":   {"key": "energy_heat",      "ko": "난방",   "en": "Heating"},
    "Hwater": {"key": "energy_hot_water", "ko": "온수",   "en": "Hot water"},
    "Water":  {"key": "energy_water",     "ko": "수도",   "en": "Water"},
}


def make_unit_id(cls: DeviceClass, n: int | None = None) -> str:
    """단위 ID를 생성합니다 — Build the ``req_unit_num`` value for a class.

    For numbered patterns like ``switch{n}`` or ``room{n}`` we substitute
    the room/switch index. For static patterns (``gas1``, ``ventil``,
    ``null``) we return as-is. ``None`` for classes with no unit_num.
    """
    if cls.unit_pattern is None:
        return ""
    if "{n}" in cls.unit_pattern:
        if n is None:
            raise ValueError(f"unit_pattern {cls.unit_pattern!r} requires n")
        return cls.unit_pattern.format(n=n)
    return cls.unit_pattern


def normalize_status(value: str) -> Any:
    """장치 상태를 표준화합니다 — Normalise a raw ``unit_status`` string.

    The wallpad uses inconsistent vocab (e.g. control verb is ``mid`` but
    status echoes ``middle``). We collapse those here so downstream entity
    code only sees one canonical form.
    """
    if value is None:
        return None
    v = value.strip().lower()
    # 환기 속도 — Vent speed normalisation
    if v == "middle":
        return "mid"
    # boolean-ish values (lights, outlets, fan power, gas valve, away mode)
    if v in ("on", "open", "set", "unoccupied"):
        return True
    if v in ("off", "closed", "close", "unset", "occupied"):
        return False
    return v


def outlet_power(value: str | None) -> bool | None:
    """콘센트 전원 / Outlet power from ``unit_status``.

    "on" / "off" 또는 "<대기전력 차단>/<전원>" (예: "unset/on"). 모르는 값은
    None 이에요. 예전에는 "unset/on" 이 그대로 문자열로 남아 늘 켜짐으로
    보였어요 (#3).
    "on" / "off", or "<standby cut>/<power>" such as "unset/on". Unknown
    values give None. "unset/on" used to stay a truthy string, so the outlet
    always showed on (#3).
    """
    power = (value or "").strip().lower().rsplit("/", 1)[-1]
    return {"on": True, "off": False}.get(power)
