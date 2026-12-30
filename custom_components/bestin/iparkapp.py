"""iPark 스마트홈 앱 — Client for the new gateway type.

이 모듈은 단지 중앙 서버(예: ``http://203.0.113.10/``)와 통신합니다.
공식 안드로이드 앱(WebView)이 사용하는 URL과 헤더를 그대로 흉내냅니다.
This client talks to the per-complex central PHP server using the same
URL and headers as the official Android app's WebView.

핵심 차이점 — Key differences from existing ``center.py`` v1 path:
  - URL은 ``/webapp/data/...``를 사용합니다 (기존 v1의 ``/mobilehome/data/...`` 아님).
    Uses ``/webapp/data/...`` (not ``/mobilehome/data/...``).
  - ``X-Requested-With: XMLHttpRequest`` 헤더가 반드시 필요합니다.
    Sends ``X-Requested-With: XMLHttpRequest`` (mandatory).
  - 난방은 별도 PHP 핸들러(``getHomeDevice_heat.php``)를 사용합니다.
    Routes thermostat traffic to ``getHomeDevice_heat.php``.
  - 로그인은 2단계입니다: GET 랜딩 → POST 인증.
    Uses the 2-step login: GET landing page → POST credentials.
  - 단지 디렉터리(i-parklife.com) 자동 조회로 IP 입력 부담을 줄입니다.
    Auto-resolves the complex IP via the i-parklife.com directory.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import time
import xml.etree.ElementTree as ET
from collections import deque
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any, Callable

import aiohttp

from homeassistant.components.climate.const import (
    ATTR_CURRENT_TEMPERATURE,
    ATTR_HVAC_MODE,
    SERVICE_SET_TEMPERATURE,
    HVACMode,
)
from homeassistant.components.fan import ATTR_PRESET_MODE
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_STATE,
    ATTR_UNIT_OF_MEASUREMENT,
    CONF_SCAN_INTERVAL,
    WIND_SPEED,
    UnitOfTemperature,
)
from homeassistant.core import CoreState, Event, HomeAssistant, State, callback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)

from .const import (
    BRAND_PREFIX,
    ENERGY_FRIENDLY_LABELS,
    IPARKAPP_PLATFORM_MAP,
    LOGGER,
    MAIN_DEVICES,
    PLATFORM_SIGNAL_MAP,
    SINGLE_CHANNEL_TYPES,
    SINGLE_ROOM_TYPES,
    SPEED_STR_HIGH,
    SPEED_STR_LOW,
    SPEED_STR_MEDIUM,
    DeviceInfo,
    DeviceProfile,
)
from .errors import IparkAppAuthError, IparkAppConnectionError
from .notify import async_clear_unavailable, async_notify_unavailable
from .iparkapp_const import (
    AJAX_HEADERS,
    CONF_IPARKAPP_PASSWORD,
    CONF_IPARKAPP_SITE,
    CONF_IPARKAPP_USERNAME,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_SESSION_REFRESH_MINUTES,
    DEVICE_CLASSES,
    ENERGY_CATEGORIES,
    ENERGY_PATH_TEMPLATE,
    ENERGY_POLL_MINUTE,
    INDEX_PATH,
    LOGIN_DATA_PATH,
    LOGIN_LANDING_PATH,
    REFERER_PAGES,
    outlet_power,
    RESULT_ERRORS_FATAL,
    RESULT_OK,
    ROOM_PROBE_RANGE,
    THERMOSTAT_IDLE_POLL_SECONDS,
    THERMOSTAT_POLL_SECONDS,
    USER_AGENT,
    DeviceClass,
    make_unit_id,
    normalize_status,
    room_temp_sensor_key,
    CONF_DUTY_MIN_REST,
    CONF_DUTY_PULSE_ORDER,
    night_setback_from_options,
    slab_upkeep_from_options,
    room_night_pulses,
    CONF_BOOST_MINUTES,
    room_valve_open_minutes,
)
from .room_sensor import room_sensor_reading
from .duty_cycle import (
    PRESET_MODES_DUTY,
    PRESET_NONE,
    DutyCycleController,
)


def _format_device_name(
    device_type: str, device_room: str, sub_id: str | None
) -> str:
    """엔티티 표시명 빌드 — Build the per-entity display suffix.

    device_info 레벨에서 'BESTIN <Type>' 가 이미 붙으므로 이 함수는 그 뒤에
    오는 '식별자 꼬리표' 만 만듭니다. 같은 장치 유형 안에서 엔티티들을 구분할
    수 있는 최소한의 정보만 포함합니다.

    Returns just the identifier suffix HA will append after the
    "BESTIN <Type>" device-group prefix. Goal: include only what
    disambiguates entities within the group.

    - Single-room types (livinglight / energy / smartlight): always live in
      room "1", so the room number is noise. Show the sub_id only.
    - Single-channel types (doorlock / gas / fan / ventil): typically have
      one channel (sub_id == "1"), so the sub_id is noise. Show the room.
    - energy with a recognised sub_id: substitute a friendly label
      ("mine_gas" → "Gas", "avg_gas" → "Gas (neighbor avg)").
    - Everything else: the v1.4.2 "{room} {sub_id_words}" form.
    """
    if device_type == "energy" and sub_id:
        label = ENERGY_FRIENDLY_LABELS.get(sub_id)
        if label is not None:
            return label
    if device_type in SINGLE_ROOM_TYPES:
        return " ".join(sub_id.split("_")) if sub_id else ""
    if device_type in SINGLE_CHANNEL_TYPES:
        return device_room
    if sub_id:
        return f"{device_room} {' '.join(sub_id.split('_'))}"
    return device_room


def latest_energy_reading(data: list[Any]) -> float | None:
    """월별 시리즈에서 최신 검침값을 뽑습니다 — Latest month's reading, or
    ``None`` when the complex has published nothing at all.

    ``getEnergyAvr_monthly_*.php`` 는 세 달치를 한 번에 돌려줍니다. 단지
    검침 서버가 값을 올리지 않는 동안에는 요청한 세 달이 **모두** ``"0"``
    으로 내려옵니다 — 지난달까지 실제 사용량이 있었더라도 그렇습니다.
    이때 0 을 그대로 쓰면 HA 에는 '이번 달 사용량 0' 이라는 거짓 값이
    기록됩니다. 게다가 mine_* 센서는 ``total_increasing`` 이라, 값이 0 으로
    떨어졌다가 복구되는 순간 HA 가 이를 '계량기 리셋' 으로 해석해 에너지
    대시보드에 없던 사용량을 통째로 더해 넣습니다.

    그래서 세 달이 전부 0/해석 불가이면 '검침값 없음' 으로 보고 ``None``
    을 돌려줍니다 (HA 표시: '알 수 없음'). 지난달 값이 살아 있는데 이번
    달만 0 인 경우는 월초에 정상적으로 일어나는 일이므로 0 을 그대로
    씁니다.

    ``getEnergyAvr_monthly_*.php`` returns three months at once. While the
    complex's metering backend publishes nothing, **all three** come back as
    ``"0"`` — including months that genuinely had usage. Reporting that 0
    writes a false "used nothing this month" into HA, and because the mine_*
    sensors are ``total_increasing``, the dip to 0 and later recovery reads
    to HA as a meter reset: it adds the whole recovered total to the Energy
    dashboard as fresh consumption.

    So an all-zero (or unparseable) series means "no reading", and we return
    ``None`` — HA renders that as Unknown and records no statistics for it. A
    zero newest month with real earlier months is just the start of a billing
    period, and passes through as a real 0.
    """
    numbers: list[float | None] = []
    for raw in data:
        try:
            numbers.append(float(raw))
        except (TypeError, ValueError):
            numbers.append(None)
    if not any(numbers):  # every month is 0.0 or unparseable
        return None
    return numbers[-1]

# 깨진 XML 응답 복구용 패턴 — Patterns used to salvage malformed replies.
# 월패드의 난방 control 응답은 XML 로서 유효하지 않지만, 우리가 필요로 하는
# 태그들 자체는 온전한 self-closing 형태입니다.
# See ``BestinIparkAppAPI._salvage_malformed``: the wallpad's heat control
# reply is not well-formed XML, but the individual tags we care about are
# intact self-closing elements inside it.
# 이 횟수만큼 연속으로 치명적 오류가 나면 폴링 간격을 늘립니다.
# Consecutive fatal replies before a never-OK device class is backed off.
ABSENT_CLASS_THRESHOLD = 5

# 백오프 중에도 이 주기마다 한 번씩은 다시 시도합니다 (60초 폴링 기준 약 1시간).
# 영구히 끄지 않는 이유는 __init__ 의 ``_class_next_probe`` 주석 참고.
# Re-probe a backed-off class this often (~1 h at the 60 s poll interval).
# Cuts a missing device from ~1,440 requests/day to ~24 while still healing
# on its own — see the ``_class_next_probe`` note in __init__ for why this is
# a backoff rather than an off-switch.
ABSENT_CLASS_RETRY_CYCLES = 60

# 동시에 보내는 요청 수 상한. 시작 직후 첫 폴링은 약 28건을 한꺼번에 보내는데,
# 단지 서버는 요청마다 월패드에 물어보고 답을 기다리므로 일부가 빈 응답으로
# 돌아올 수 있습니다.
# At most this many requests in flight. The first poll after a start sends
# about 28 at once, and the complex server relays each one to the wallpad and
# waits, so some could come back blank.
MAX_CONCURRENT_REQUESTS = 3

# 세션 갱신이 이만큼 연속 실패하면 HA 알림을 띄웁니다.
# Consecutive session-refresh failures before raising a user-facing
# notification. Kept above 1 so a single dropped request stays silent.
REFRESH_FAILURES_BEFORE_NOTIFY = 2

_SERVICE_RESULT_RE = re.compile(r"<service\b[^>]*\bresult\s*=\s*\"([^\"]*)\"")
_ATTR_RE = re.compile(r"([\w:.-]+)\s*=\s*\"([^\"]*)\"")


@lru_cache(maxsize=8)
def _self_closing_re(tag: str) -> re.Pattern[str]:
    """``<tag ... />`` 의 속성 문자열만 캡처합니다 — Match one self-closing tag."""
    return re.compile(rf"<{re.escape(tag)}\b([^>]*?)/?>")



def room_sensor_celsius(state: State | None) -> float | None:
    """센서 상태를 °C 숫자로: A sensor state as °C, or None if unusable."""
    if state is None:
        return None
    try:
        value = float(state.state)
    except (TypeError, ValueError):
        return None  # unavailable / unknown / non-numeric
    if state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfTemperature.FAHRENHEIT:
        value = (value - 32) * 5 / 9
    return round(value, 2)

def _describe(ex: BaseException) -> str:
    """오류 종류와 내용 / Error type and message.

    TimeoutError 처럼 내용이 빈 오류도 로그와 문제 신고에 종류가 보이게 합니다.
    Errors with an empty message, such as TimeoutError, still show their type
    in the log and in problem reports.
    """
    return f"{type(ex).__name__}: {ex}" if str(ex) else type(ex).__name__

def decode_body(raw: bytes, charset: str | None = None) -> str:
    """응답 바이트를 글자로 / Decode a reply body.

    정상 응답에는 동·호수가 한글로 들어 있어요. 어떤 단지 서버는 XML 에
    utf-8 이라고 적어 두고 실제로는 EUC-KR 로 보내서, ``resp.text()`` 가
    UnicodeDecodeError 를 내고 그 장치가 조용히 사라졌어요 (#3, 위례2차).
    헤더의 charset, UTF-8, CP949 순서로 시도해요.

    A good reply carries the unit (동/호) in Korean. Some complex servers
    declare utf-8 but send EUC-KR, so ``resp.text()`` raised
    UnicodeDecodeError and every device that answered vanished without a
    log line (#3, Wirye 2). Try the header charset, UTF-8, then CP949.
    """
    for encoding in (charset, "utf-8", "cp949"):
        if not encoding:
            continue
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")

class BestinIparkAppAPI:
    """단지 중앙 서버 클라이언트 — Per-complex central-server client.

    Intentionally mirrors the surface of ``BestinCenterAPI`` so the existing
    ``hub.py`` plumbing and HA entity platforms see the same shape. Only the
    on-the-wire protocol differs.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        entity_groups: dict[str, set[str]],
        hub_id: str,
        add_device_callback: Callable,
    ) -> None:
        """초기화 — Initialise client and HTTP session."""
        self.hass = hass
        self.entry = entry
        self.entity_groups = entity_groups
        self.hub_id = hub_id
        self.add_device_callback = add_device_callback

        site: dict[str, str] = entry.data[CONF_IPARKAPP_SITE]
        self.host: str = site["ip"]
        self.site = site
        self.username: str = entry.data[CONF_IPARKAPP_USERNAME]
        self.password: str = entry.data[CONF_IPARKAPP_PASSWORD]

        # 표시용 version 마커 — climate.py 가 신/구 enqueue_command 프로토콜을
        # 고를 때 'truthy version' 을 검사합니다. center.py 와 동일한 새 프로토콜
        # ("room=on/22/24" 같은 슬래시 페이로드) 을 사용해야 하므로 truthy 값
        # 을 노출합니다. v1.4.2 까지는 이 attr 이 없어서 climate.py 가 v1
        # ``mode=bool`` 분기로 빠졌고, iparkapp 가 그 분기를 이해하지 못해
        # OFF · setpoint 명령이 모두 무시되었습니다.
        # Tag the API as a "new-protocol" gateway. climate.py uses
        # ``getattr(api, CONF_VERSION, False)`` to choose between the legacy
        # RS-485 ``mode=bool`` payload and the slash-joined ``room=on/22/24``
        # payload (center.py / iparkapp share the latter). Without a truthy
        # marker climate.py used the legacy path, which iparkapp's
        # ``enqueue_command`` did not understand — silently dropping OFF and
        # turning every setpoint change into "on/<bool-as-int>". v1.4.3.
        self.version: str = "iparkapp"

        self.session: aiohttp.ClientSession = aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(),
            cookie_jar=aiohttp.CookieJar(unsafe=True),
        )
        self._request_slots = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

        self.devices: dict[str, DeviceProfile] = {}
        self.tasks: list[Any] = []

        # 듀티 사이클 컨트롤러 — Always present. Per-room slow duty cycling
        # is engaged when the user picks a non-'none' preset_mode on a
        # thermostat entity. Cycle periods are minutes-scale (time-
        # proportional control), not high-frequency PWM.
        self.duty_cycle: DutyCycleController = DutyCycleController(
            send_command=self.send_temper_raw_command,
            on_state_change=self._duty_cycle_changed,
            pulse_order=entry.options.get(CONF_DUTY_PULSE_ORDER),
            room_pulse_min=room_valve_open_minutes(entry.options),
            night_setback=night_setback_from_options(entry.options),
            slab_upkeep=slab_upkeep_from_options(entry.options),
            room_night_pulses=room_night_pulses(entry.options),
            boost_minutes=entry.options.get(CONF_BOOST_MINUTES),
            min_rest_minutes=entry.options.get(CONF_DUTY_MIN_REST),
            refresh=self._read_room_now,
        )
        # 방마다 고른 온도계 (방 번호 → entity_id). 온도조절기 기기 페이지의
        # 선택 엔티티가 옵션에 저장해요. 웹앱 경로에서는 월패드 온도가 정수로
        # 내림되어 오고 (월패드 자체는 0.5 단위, RS-485 경로는 해당 없음)
        # 실제보다 높게 읽히는 경우가 많아, 고른 방은 이 센서 값으로 듀티
        # 사이클을 제어하고 화면에도 표시합니다.
        # Each room's thermometer (room number -> entity_id), saved in the
        # options by the select entity on the thermostat device page. Over this web app path the wallpad reading
        # arrives rounded down to whole degrees (the wall unit shows halves;
        # RS-485 is not affected), and the wall unit often reads high, so
        # mapped rooms are duty-cycled on, and display, the sensor's value.
        self.room_sensors: dict[int, str] = {
            room: entity_id
            for room in ROOM_PROBE_RANGE
            if (entity_id := entry.options.get(room_temp_sensor_key(room)))
        }
        # 방마다 센서 구독 해제 함수 / Each room's sensor unsubscribe.
        self._room_sensor_unsub: dict[int, Any] = {}
        # 세션 갱신 주기 판단용 내부 상태입니다. v1.4.12 부터는 엔티티 속성
        # 으로 노출하지 않습니다 — 30초마다 값이 바뀌는 탓에 모든 엔티티가
        # 폴링마다 recorder 행을 하나씩 남겼습니다 (device.py 참고).
        # Internal bookkeeping for the session-refresh schedule. No longer
        # exposed as entity attributes since v1.4.12: because they changed on
        # every 30 s poll, they made every entity write a recorder row per
        # poll even when nothing had changed. See device.py.
        self.last_update_time: datetime = datetime.now()
        self.last_sess_refresh: datetime = datetime.now()
        # 객실(room) 디바이스가 실제로 존재하는지 결과 캐시 — Cache of which
        # room-scoped devices actually exist so we don't poll dead rooms.
        self._room_exists: dict[tuple[str, int], bool] = {}
        # status_map 의 unit_cnt 캐시 — Cached <status_map unit_cnt="N"> per
        # device class. For heat, anything beyond ``unit_cnt`` is not a
        # controllable thermostat and is dropped (v1.4.11 — see
        # ``_dispatch_status``).
        self._unit_cnt: dict[str, int] = {}
        # 세대에 없는 장치 클래스는 폴링 간격을 늘립니다 — Back off on device
        # classes this household doesn't have. ``_room_exists`` only covers
        # room-scoped classes; a one-per-home class (gas / ventil / doorlock)
        # the wallpad doesn't serve just answered ``result="fail"`` forever —
        # ~2,800 wasted requests a day for a gas valve the flat lacks.
        #
        # 완전히 끄지 않고 주기적으로 다시 시도합니다. 도어락처럼 간헐적으로
        # 실패하는 장치가 재시작 직후 우연히 연속 실패하면 영구히 꺼져버리기
        # 때문입니다 — 그건 진짜 고장보다 나쁩니다.
        # Deliberately a backoff, not an off-switch: a class that fails
        # intermittently (the doorlock does) could lose its first few polls
        # after a restart by chance and would then stay dark until the next
        # reload. Re-probing keeps the saving while guaranteeing recovery.
        self._poll_cycle: int = 0
        self._class_fatal_streak: dict[str, int] = {}
        self._class_ever_ok: set[str] = set()
        self._class_next_probe: dict[str, int] = {}
        self._class_backed_off: set[str] = set()
        # v1.4.15: 위 네 가지는 객실 단위 장치에도 쓰입니다. 키는 클래스 단위면
        # ``cls.key``, 객실 단위면 ``(cls.key, room)`` 입니다. 객실이 없을 때
        # 월패드가 빈 응답 대신 ``fail`` 을 돌려주면 예전에는 그 객실을 매 폴링
        # 영원히 다시 물었습니다.
        # v1.4.15: the four structures above also cover room-scoped devices,
        # keyed by ``cls.key`` for a whole class or ``(cls.key, room)`` for one
        # room. A missing room that answers ``fail`` rather than an empty reply
        # used to be asked about again on every poll, forever.

        # 방별 난방 다음 폴링 시각 (time.monotonic 기준). 없거나 0 이면 첫 폴링에
        # 바로 묻습니다.
        # When each room's thermostat is next due (time.monotonic). A missing
        # entry or 0 means the next poll asks straight away.
        self._temper_room_next: dict[int, float] = {}
        self._poll_running: bool = False

        # 세션 갱신 연속 실패 횟수 — Consecutive session-refresh failures.
        # 첫 실패는 흔한 일시적 끊김이므로 알리지 않고, 연속으로 실패할 때만
        # (기본 15분 주기 → 약 30분) 사용자에게 알립니다.
        # One failed refresh is an ordinary blip; only a run of them means the
        # complex server is actually down, so the notification waits for
        # ``REFRESH_FAILURES_BEFORE_NOTIFY`` in a row (~30 min at the default
        # 15 min refresh interval).
        self._refresh_failures: int = 0

        # v1.4.23: 진단용 기록입니다. 메모리에만 있고 로그 수준과 상관없이
        # 늘 쌓이므로, 문제 신고에 디버그 로그를 따로 켤 필요가 없습니다.
        # Diagnostics records (v1.4.23). Memory only, and always on whatever
        # the log level, so a problem report needs no debug logging.
        self._events: deque[dict[str, Any]] = deque(maxlen=300)
        self._last_status: dict[str, dict[str, Any]] = {}
        self._last_bad_reply: dict[str, str] = {}
        self._last_login: str | None = None

    # ------------------------------------------------------------------
    # 라이프사이클 — Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """로그인 후 폴링 스케줄을 시작합니다 — Login then schedule polling."""
        await self._login()
        await self._prime_session()

        poll_interval = timedelta(
            seconds=self.entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_POLL_INTERVAL)
        )
        refresh_interval = timedelta(minutes=DEFAULT_SESSION_REFRESH_MINUTES)

        self.hass.create_task(self._poll_all())
        self.hass.create_task(self._poll_energy())
        self.tasks = [
            async_track_time_interval(self.hass, self._scheduled_poll, poll_interval),
            async_track_time_change(
                self.hass,
                self._scheduled_energy_poll,
                minute=ENERGY_POLL_MINUTE,
                second=0,
            ),
            async_track_time_interval(
                self.hass, self._scheduled_refresh, refresh_interval
            ),
        ]
        self._track_room_sensors()
        self.duty_cycle.start(self.hass)
        # 재시도 끝에 살아난 경우 남아 있던 장애 알림을 지웁니다.
        # Clear any outage notification left over from earlier retries.
        async_clear_unavailable(self.hass, self.entry)
        LOGGER.info(
            "iPark 스마트홈 앱 연동 시작 — Started iParkApp client for %s (%s)",
            self.site.get("sitename", self.host),
            self.host,
        )

    async def stop(self) -> None:
        """모든 작업 중지 — Cancel scheduled tasks and close the HTTP session."""
        for cancel in [*self.tasks, *self._room_sensor_unsub.values()]:
            try:
                cancel()
            except Exception:  # pragma: no cover — defensive
                pass
        self.tasks = []
        self._room_sensor_unsub = {}
        await self.duty_cycle.stop()
        if not self.session.closed:
            await self.session.close()

    # ------------------------------------------------------------------
    # 객실 온도 센서: Room temperature sensors (v1.4.16)
    # ------------------------------------------------------------------

    def _track_room_sensors(self) -> None:
        """매핑된 센서 구독: Follow the mapped room sensors.

        센서 값은 바뀔 때마다 바로 반영되므로 단지 서버 폴링을 더 하지 않습니다.
        Sensor changes apply as they happen, without any extra requests to
        the complex server.
        """
        for room in list(self.room_sensors):
            self._follow_room_sensor(room)
        if self.room_sensors:
            LOGGER.info(
                "객실 온도 센서 사용: using room sensors for %s",
                ", ".join(f"room {r}: {e}" for r, e in sorted(self.room_sensors.items())),
            )

    def _follow_room_sensor(self, room: int) -> None:
        """한 방의 센서를 (다시) 구독 / (Re)subscribe one room's sensor."""
        if (unsub := self._room_sensor_unsub.pop(room, None)) is not None:
            unsub()
        entity_id = self.room_sensors.get(room)
        if entity_id is None:
            return
        self._apply_room_sensor(room, self.hass.states.get(entity_id))
        self._room_sensor_unsub[room] = async_track_state_change_event(
            self.hass, [entity_id], self._room_sensor_changed
        )

    def room_settings(self) -> tuple[bool, bool]:
        """기기 페이지에 둘 방별 설정 / Per-room settings for the device page:
        (thermometer, valve open time). Every room here has both."""
        return True, True

    def set_room_sensor(self, room: int, entity_id: str | None) -> None:
        """기기 페이지에서 방 온도계를 바꿈 / The device page picked a room's
        thermometer (None = the wallpad). Applies at once, no reload."""
        if self.room_sensors.get(room) == entity_id:
            return
        device = self.devices.get(f"{BRAND_PREFIX}_temper_{room}")
        if entity_id:
            self.room_sensors[room] = entity_id
            if device is not None and isinstance(device.info.state, dict):
                # 월패드 값을 남겨 둬야 다시 월패드로 돌아갈 수 있어요.
                # Keep the wallpad's reading, so going back to it works.
                state = dict(device.info.state)
                state.setdefault("wallpad_temperature", state.get(ATTR_CURRENT_TEMPERATURE))
                state["temperature_sensor"] = entity_id
                device.info.state = state
            # 다른 센서라 배운 차이는 버려요 / A different sensor: drop
            # what was learned about the old one.
            self.duty_cycle.clear_sensor(room)
            self._follow_room_sensor(room)
            return
        self.room_sensors.pop(room, None)
        self._follow_room_sensor(room)
        self.duty_cycle.clear_sensor(room)
        if device is None or not isinstance(device.info.state, dict):
            return
        state = dict(device.info.state)
        state.pop("temperature_sensor", None)
        wallpad = state.pop("wallpad_temperature", None)
        if wallpad is not None:
            state[ATTR_CURRENT_TEMPERATURE] = wallpad
        device.info.state = state
        device.update_callbacks()

    @callback
    def _room_sensor_changed(self, event: Event) -> None:
        entity_id = event.data["entity_id"]
        for room, mapped in self.room_sensors.items():
            if mapped == entity_id:
                self._apply_room_sensor(room, event.data.get("new_state"))

    def _apply_room_sensor(self, room: int, state: State | None) -> None:
        self.duty_cycle.set_sensor_temp(room, *room_sensor_reading(state))
        device = self.devices.get(f"{BRAND_PREFIX}_temper_{room}")
        if device is None or not isinstance(device.info.state, dict):
            return  # 첫 폴링 전: before the first poll; it applies the value.
        shown = self._room_temperature(
            self.duty_cycle.room_temp(room),
            device.info.state.get("wallpad_temperature"),
            device.info.state.get(ATTR_CURRENT_TEMPERATURE),
        )
        self._optimistic_temper_state(room, **{ATTR_CURRENT_TEMPERATURE: shown})

    def _room_temperature(
        self, sensor_temp: float | None, wallpad: float | None, previous: float | None
    ) -> float | None:
        """방 온도로 보여 줄 값 / The temperature to show for a mapped room.

        센서 값이 있으면 센서 값이에요. HA 가 시작하거나 멈추는 중에는 센서가
        아직 없거나 사라지는 중이라, 월패드 값으로 바꾸지 않고 이전 값을 둬요.
        그렇지 않으면 다시 시작할 때마다 그래프에 월패드 값이 한 번 튀어요.
        HA 가 실행 중인데 센서가 죽어 있으면 월패드 값을 써요.

        The sensor when it has a value. While HA starts or stops, the sensor
        is not loaded yet or is going away, so keep the previous value instead
        of switching to the wallpad: otherwise every restart puts a one-off
        wallpad spike in the history graph. With HA running and the sensor
        dead, fall back to the wallpad.
        """
        if sensor_temp is not None:
            return sensor_temp
        # is_running 은 시작 중에도 참이라 상태를 직접 봐요.
        # is_running is also true while starting, so check the state itself.
        if self.hass.state is not CoreState.running:
            return previous
        return wallpad

    @callback
    async def _scheduled_poll(self, now: datetime) -> None:
        self.last_update_time = now
        await self._poll_once()

    async def _poll_once(self) -> None:
        # 이전 폴링이 아직 끝나지 않았으면 건너뜁니다. 서버가 느리거나 멈추면
        # 요청이 3건씩 15초 시간 초과까지 기다려 폴링 한 번이 60초를 넘길 수
        # 있고 (첫 폴링은 약 28건), 그대로 두면 새 폴링이 겹쳐 쌓였습니다.
        # Skip while the previous poll is still running. With the server slow
        # or down, requests wait out a 15 s timeout three at a time, so one
        # poll can outlast the 60 s interval (the first one sends about 28
        # requests), and polls used to pile up on top of each other.
        if self._poll_running:
            LOGGER.debug("이전 폴링이 진행 중, 건너뜀 / previous poll still running, skipping")
            return
        self._poll_running = True
        try:
            await self._poll_all()
        except Exception as ex:  # noqa: BLE001 — log everything so HA shows it
            LOGGER.exception("폴링 실패 / Polling failed: %s", _describe(ex))
        finally:
            self._poll_running = False

    @callback
    async def _scheduled_energy_poll(self, now: datetime) -> None:
        try:
            await self._poll_energy()
        except Exception as ex:  # noqa: BLE001
            LOGGER.exception("에너지 폴링 실패 / Energy polling failed: %s", _describe(ex))

    @callback
    async def _scheduled_refresh(self, now: datetime) -> None:
        self.last_sess_refresh = now
        try:
            await self._login()
        except Exception as ex:  # noqa: BLE001
            LOGGER.exception("세션 갱신 실패 / Session refresh failed: %s", _describe(ex))
            self._refresh_failures += 1
            if self._refresh_failures >= REFRESH_FAILURES_BEFORE_NOTIFY:
                async_notify_unavailable(
                    self.hass,
                    self.entry,
                    f"{type(ex).__name__}: {ex}",
                )
        else:
            if self._refresh_failures:
                LOGGER.info(
                    "세션 갱신 복구 — Session refresh recovered after %d failure(s).",
                    self._refresh_failures,
                )
            self._refresh_failures = 0
            async_clear_unavailable(self.hass, self.entry)

    # ------------------------------------------------------------------
    # 인증 — Authentication
    # ------------------------------------------------------------------

    async def _login(self) -> None:
        """2단계 로그인 — Two-step login (GET landing, then POST credentials)."""
        landing_url = f"http://{self.host}{LOGIN_LANDING_PATH}"
        landing_params = {
            "device": "WA",
            "login_ide": self.username,
            "login_pwd": self.password,
            "SITEWeather": self.site.get("weather", ""),
            "SITELat": self.site.get("lat", ""),
            "SITELng": self.site.get("lng", ""),
        }
        try:
            async with self.session.get(
                landing_url,
                params=landing_params,
                headers={"User-Agent": USER_AGENT},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                resp.raise_for_status()
                # PHPSESSID 쿠키가 세션 쿠키 저장소에 자동 저장됩니다.
                # The PHPSESSID cookie lands in the cookie jar automatically.

            data_url = f"http://{self.host}{LOGIN_DATA_PATH}"
            data_body = {
                "device": "WA",
                "login_ide": self.username,
                "login_pwd": self.password,
                "siteweather": self.site.get("weather", ""),
                "sitelat": self.site.get("lat", ""),
                "sitelng": self.site.get("lng", ""),
            }
            async with self.session.post(
                data_url,
                data=data_body,
                headers={"User-Agent": USER_AGENT, **AJAX_HEADERS},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                resp.raise_for_status()
                try:
                    payload = await resp.json(content_type=None)
                except (aiohttp.ClientError, ValueError) as ex:
                    # 서버가 점검 페이지나 HTML 오류를 돌려주는 경우입니다.
                    # A maintenance page or HTML error instead of the JSON
                    # reply — the server is up but not serving the app.
                    raise IparkAppConnectionError(
                        f"로그인 응답을 해석할 수 없습니다 / "
                        f"Login reply was not JSON: {ex}"
                    ) from ex
                ret = str(payload.get("ret", ""))
                self._last_login = f"ret={ret} msg={payload.get('msg', '')}"
                self._note("login", result=ret, error=None if ret == "success" else str(payload.get("msg", "")))
                if ret != "success":
                    LOGGER.error(
                        "로그인 실패 — iParkApp login failed: %s", payload
                    )
                    detail = str(payload.get("msg") or payload)
                    # '..._fair' 는 서버가 자격 증명을 거부했다는 뜻입니다
                    # (config_flow 의 v1 로그인과 동일한 규칙). 그 외의 실패는
                    # 서버 쪽 문제로 보고 재시도 대상으로 둡니다.
                    # '..._fair' is the server's credential rejection (same
                    # rule config_flow uses for the v1 login). Anything else
                    # is treated as a server-side fault worth retrying —
                    # wrongly prompting for a password during an outage is
                    # worse than retrying a genuinely wrong one.
                    if "fair" in ret.lower():
                        raise IparkAppAuthError(detail)
                    raise IparkAppConnectionError(detail)
                LOGGER.debug("iParkApp login OK: %s", payload)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as ex:
            LOGGER.error("로그인 네트워크 오류 / iParkApp login network error: %s", _describe(ex))
            self._last_login = f"network error: {type(ex).__name__}: {ex}"
            self._note("login", result="network_error", error=f"{type(ex).__name__}: {ex}")
            raise IparkAppConnectionError(
                f"{type(ex).__name__}: {ex}" if str(ex) else type(ex).__name__
            ) from ex

    async def _prime_session(self) -> None:
        """세션 프라이밍 — Touch index.php so the wallpad IPC channel registers."""
        try:
            async with self.session.get(
                f"http://{self.host}{INDEX_PATH}",
                headers={"User-Agent": USER_AGENT},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                resp.raise_for_status()
        except aiohttp.ClientError as ex:
            LOGGER.warning("세션 프라이밍 실패 / Session prime failed: %s", _describe(ex))

    # ------------------------------------------------------------------
    # 저수준 요청 — Low-level requests
    # ------------------------------------------------------------------

    async def _request(
        self,
        path: str,
        params: dict[str, str | int],
        *,
        referer_path: str = "/webapp/index.php",
        quiet: bool = False,
    ) -> str | None:
        """공통 GET 요청 — Authenticated GET with required AJAX headers.

        ``quiet`` 이면 실패를 DEBUG 로만 남깁니다. 한 번도 응답한 적 없는
        장치(이 집의 가스 등)가 매시 재시도 때마다 경고를 남기지 않게 합니다.

        With ``quiet`` a failure is logged at DEBUG only, so a device that has
        never answered (gas on some installs) does not leave a warning on
        every hourly re-probe.
        """
        url = f"http://{self.host}{path}"
        headers = {
            "User-Agent": USER_AGENT,
            "Referer": f"http://{self.host}{referer_path}",
            **AJAX_HEADERS,
        }
        try:
            async with self._request_slots, self.session.get(
                url,
                params=params,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                resp.raise_for_status()
                return decode_body(await resp.read(), resp.charset)
        except (aiohttp.ClientError, asyncio.TimeoutError) as ex:
            # 전체 시간 초과는 ClientError 가 아니라 TimeoutError 로 옵니다.
            # v1.4.18 까지는 이 경우가 잡히지 않아 로그 없이 사라졌습니다.
            # A total timeout raises TimeoutError, not ClientError. Up to
            # v1.4.18 it escaped here and vanished without a log line.
            # 경로만으로는 어느 장치인지 알 수 없어 요청 값도 함께 남깁니다.
            # The path alone does not say which device failed, so the
            # request values are logged too.
            detail = "".join(f" {key}={val}" for key, val in params.items())
            self._note(
                "http",
                cls=str(params.get("req_name", path)).replace("remote_access_", ""),
                room=params.get("req_dev_num") or params.get("req_unit_num"),
                result="request_failed",
                error=str(ex) or type(ex).__name__,
            )
            (LOGGER.debug if quiet else LOGGER.warning)(
                "요청 실패 — Request failed (%s%s): %s",
                path,
                detail,
                str(ex) or type(ex).__name__,
            )
            return None

    @staticmethod
    def _salvage_malformed(body: str) -> tuple[str | None, ET.Element | None]:
        """깨진 XML 응답에서 필요한 값만 건져냅니다 — Salvage a non-well-formed reply.

        ``getHomeDevice_heat.php`` 의 **control** 응답은 XML 로서 유효하지
        않습니다 (태그가 맞지 않음). 하지만 그 안의
        ``<service ... result="ok"/>`` 와 ``<status_info .../>`` 행은 멀쩡한
        self-closing 태그입니다. 엄격한 파서가 문서 전체를 버리는 바람에
        v1.4.11 까지는 **모든 온도조절기 명령이** 실제로는 성공했는데도
        '제어 실패' 경고를 남겼고, 응답에 실려 온 최신 상태(에코)도 함께
        버려졌습니다. status 응답과 다른 장치(livinglight 등)의 응답은
        정상이므로, 이 경로는 오직 깨진 응답에서만 동작합니다.

        The **control** reply from ``getHomeDevice_heat.php`` is not
        well-formed XML — its tags don't match up. The parts we actually need
        (``<service ... result="ok"/>`` and the ``<status_info .../>`` rows)
        are perfectly good self-closing tags inside it, but a strict parse
        throws the whole document away. Through v1.4.11 that made *every*
        thermostat command log "제어 실패 / control failed" even though the
        wallpad had accepted it, and discarded the post-state the reply
        carried. Status replies and the other device classes are well-formed,
        so this path only ever runs on the broken ones.

        Tag-shape agnostic on purpose: we don't reconstruct the document, we
        just lift the self-closing rows we understand into a synthetic root.
        """
        result_match = _SERVICE_RESULT_RE.search(body)
        if result_match is None:
            return None, None

        root = ET.Element("imap")
        for tag in ("status_map", "status_info"):
            for raw_attrs in _self_closing_re(tag).findall(body):
                element = ET.SubElement(root, tag)
                for name, value in _ATTR_RE.findall(raw_attrs):
                    element.set(name, value)
        return result_match.group(1), root

    @classmethod
    def _parse_xml_result(cls, body: str | None) -> tuple[str | None, ET.Element | None]:
        """``<service result="...">`` 의 result 값과 root 요소를 반환합니다.
        Return the ``result`` attribute and root element from a wallpad XML response."""
        if not body or not body.strip():
            return None, None
        try:
            root = ET.fromstring(body)
        except ET.ParseError as ex:
            # 엄격한 파싱 실패 시 건져내기를 시도합니다 — try to salvage before
            # declaring failure; see ``_salvage_malformed``.
            result, salvaged = cls._salvage_malformed(body)
            if result is not None:
                LOGGER.debug(
                    "XML 복구 — recovered a malformed reply (result=%s, %d row(s)): %s",
                    result, len(salvaged or ()), ex,
                )
                return result, salvaged
            LOGGER.debug("XML 파싱 실패 — XML parse failed: %s; body=%r", ex, body[:500])
            return None, None
        service = root.find(".//service")
        if service is None:
            return None, root
        return service.get("result"), root

    # ------------------------------------------------------------------
    # 장치 등록 (center.py 의 패턴을 그대로 따릅니다)
    # Device registration (mirrors center.py's pattern so HA platforms work as-is)
    # ------------------------------------------------------------------

    @staticmethod
    def _short_hash(s: str) -> str:
        """결정적 해시 — Deterministic short hash (mirrors center.py).

        Python's built-in ``hash()`` is randomised per process, which would
        change unique_ids on every HA restart and orphan entities. Use
        sha256-based base64 truncation instead so the suffix is stable.
        """
        digest = hashlib.sha256(s.encode()).digest()
        return base64.urlsafe_b64encode(digest)[:8].decode("utf-8").upper()

    def _initial_device(
        self, device_id: str, sub_id: str | None, state: Any
    ) -> DeviceProfile:
        """장치 프로파일을 초기화/조회합니다 — Get-or-create a DeviceProfile."""
        device_type, device_room = device_id.split("_", 1)
        did_suffix = f"_{sub_id}" if sub_id else ""
        full_device_id = f"{BRAND_PREFIX}_{device_id}{did_suffix}"

        # 표시명에는 식별자 부분만 넣습니다. 장치 유형(예: 'Heating')은
        # device_info 레벨에서 'BESTIN Heating' 처럼 한 번만 붙으므로,
        # 엔티티 이름에 다시 넣으면 'BESTIN Heating Heating 1' 처럼
        # 중복됩니다. v1.4.3 에서 식별자 노이즈 제거: 단일-방 유형은 device_room
        # ("1") 을 생략, 단일-채널 유형은 sub_id 를 생략, 에너지는 친근한 라벨
        # 매핑을 사용합니다.
        # Entity name carries only the identifier suffix. v1.4.3: collapse
        # redundant prefixes (single-room types drop the always-"1" room,
        # single-channel types drop the always-"1" sub_id) and replace cryptic
        # energy sub_ids ("avg_elec", "mine_gas") with friendly labels.
        device_name = _format_device_name(device_type, device_room, sub_id)

        if sub_id and not sub_id.isdigit():
            device_type_lookup = (
                f"{device_type}:{''.join(filter(str.isalpha, sub_id))}"
            )
        else:
            device_type_lookup = device_type

        if device_type_lookup not in MAIN_DEVICES:
            uid_suffix = f"-{self._short_hash(self.hub_id)}"
        else:
            uid_suffix = ""
        unique_id = f"{full_device_id}{uid_suffix}"

        if full_device_id not in self.devices:
            info = DeviceInfo(
                device_type=device_type_lookup,
                name=device_name,
                room=device_room,
                state=state,
                device_id=full_device_id,
            )
            self.devices[full_device_id] = DeviceProfile(
                enqueue_command=self.enqueue_command,
                domain=IPARKAPP_PLATFORM_MAP.get(
                    device_type_lookup, IPARKAPP_PLATFORM_MAP.get(device_type, "sensor")
                ),
                unique_id=unique_id,
                info=info,
            )
        return self.devices[full_device_id]

    def _set_device(
        self,
        device_type: str,
        device_number: int,
        unit_id: str | None,
        status: Any,
    ) -> None:
        """장치 상태를 갱신하고 필요시 콜백을 발생시킵니다 — Update device state."""
        if device_type not in IPARKAPP_PLATFORM_MAP:
            LOGGER.debug("지원되지 않는 장치 유형 — Unsupported device type: %s", device_type)
            return

        device_id = f"{device_type}_{device_number}"
        device = self._initial_device(device_id, unit_id, status)

        if unit_id and not unit_id.isdigit():
            looked_up = (
                f"{device_type}:{''.join(filter(str.isalpha, unit_id))}"
            )
            platform = IPARKAPP_PLATFORM_MAP.get(
                looked_up, IPARKAPP_PLATFORM_MAP[device_type]
            )
        else:
            platform = IPARKAPP_PLATFORM_MAP[device_type]

        if device.unique_id not in self.entity_groups.get(platform, set()):
            signal = PLATFORM_SIGNAL_MAP[platform]
            before_add = device.info.state
            self.add_device_callback(signal, device)
            if device.info.state is not before_add:
                # 엔티티를 추가하면서 상태가 바뀌었어요 (재시작 전 프리셋 복원).
                # 그쪽이 더 새로우니 덮어쓰지 않아요.
                # Adding the entity changed the state (it restored the preset
                # from before the restart). That is newer, so keep it.
                return

        if device.info.state != status:
            device.info.state = status
            device.update_callbacks()

    def _optimistic_state(self, full_device_id: str, new_state: Any) -> None:
        """클라이언트 사이드 즉시 반영 — Push state to a device entity.

        제어 명령 후 ``_request_control`` 의 echo 가 ~1.7 s HTTP RTT 안에
        실제 상태를 반영하지만, 사용자 클릭과 화면 갱신 사이의 가시 지연을
        제거하기 위해 명령 송신 직전에 예상 상태를 즉시 적용합니다. 서버
        echo 가 도착하면 진실값으로 덮어쓰여지므로 부정확한 optimism 도
        결국 자동 보정됩니다 (e.g. 명령 실패 시 다음 echo / 폴링이 원래
        상태로 되돌림).

        Push the predicted post-command state to the local DeviceProfile
        before the network round-trip so HA UI flips in <50 ms instead of
        waiting for the ~1.7 s server echo. ``_request_control``'s echo
        path will overwrite with ground truth as soon as the response
        arrives, so a wrong optimistic guess self-corrects on the next
        echo or poll.

        For dict states, ``new_state`` should also be a dict — keys are
        merged on top of the existing state. For scalar bool/string states
        (lights, switches), ``new_state`` replaces the value entirely.
        """
        device = self.devices.get(full_device_id)
        if device is None:
            return
        existing = device.info.state
        if isinstance(existing, dict) and isinstance(new_state, dict):
            device.info.state = {**existing, **new_state}
        else:
            device.info.state = new_state
        device.update_callbacks()

    async def _read_room_now(self, room: int) -> None:
        """명령 전후에 그 방을 읽어요 / Read a room before and after each
        command (the controller follows a change just made at the wall and
        confirms the command took)."""
        await self._fetch_class(DEVICE_CLASSES["temper"], room=room)

    def _duty_cycle_changed(self, room: int, st: Any) -> None:
        """제어기 상태가 바뀌면 바로 보여 줘요 / Show controller changes now.

        펄스를 켜고 끌 때, 프리셋이나 온도를 바꿀 때 불려요. 다음 폴링까지
        (끈 방은 30 분) 기다리지 않고 단계와 프리셋을 엔티티에 넣어요.
        Called when a pulse opens or closes and when the preset or setpoint
        changes, so the entity shows the phase and preset without waiting
        for the next poll (30 min for a room that is off).
        """
        device = self.devices.get(f"{BRAND_PREFIX}_temper_{room}")
        if device is None or not isinstance(device.info.state, dict):
            return  # 첫 폴링 전이에요 / before the first poll
        state = {
            k: v for k, v in device.info.state.items()
            if not k.startswith("duty_cycle_")
        }
        state["preset_mode"] = st.preset
        telemetry = self.duty_cycle.telemetry(room)
        if telemetry:
            state.update(telemetry)
        if self.duty_cycle.has_preset(room):
            # 쉬는 프리셋도 기억한 목표를 보여 줘요 / A paused preset shows
            # its remembered target too.
            state[SERVICE_SET_TEMPERATURE] = st.user_setpoint
        device.info.state = state
        device.update_callbacks()

    def _optimistic_temper_state(self, room_id: int, **fields: Any) -> None:
        """Convenience wrapper for temper entities — keeps the v1.4.3 call
        sites working unchanged while the heavy lifting moves to
        ``_optimistic_state``."""
        self._optimistic_state(f"{BRAND_PREFIX}_temper_{room_id}", dict(fields))

    def restore_duty_cycle_state(
        self, room: int, preset: str, setpoint: float | None = None,
        heating: bool = False, pulse_at: datetime | None = None,
    ) -> bool:
        """HA 재시작 후 객실 듀티 사이클 복원 — Restore a room's duty cycle.

        ``climate.py`` 가 RestoreEntity 로 읽어온 마지막 상태를 넘겨 호출합니다.
        컨트롤러 상태를 되살린 뒤, 다음 폴링을 기다리지 않고 엔티티
        속성에 즉시 반영해 재시작 직후에도 UI 가 올바른 프리셋을 보여줍니다.

        Called by ``climate.py`` with the last state RestoreEntity recovered.
        Revives the controller state, then pushes it into the entity right away
        so the UI shows the correct preset immediately instead of reverting to
        'none' until the next poll.

        게이트웨이별 진입점입니다 — center.py / controller.py 에는 듀티 사이클
        컨트롤러가 없으므로 이 메서드도 없습니다. climate.py 는 존재 여부를
        확인하고 호출합니다.
        Gateway-specific entry point: center.py / controller.py have no
        duty-cycle controller and therefore no such method, so climate.py
        checks for it before calling.
        """
        if not self.duty_cycle.restore_room(room, preset, setpoint, heating, pulse_at):
            return False
        state = self.duty_cycle.get_room(room)
        if state is not None:
            self._optimistic_temper_state(
                room,
                preset_mode=state.preset,
                **{SERVICE_SET_TEMPERATURE: state.user_setpoint},
            )
        return True

    def get_devices_from_domain(self, domain: str) -> list:
        """플랫폼별 등록된 장치 목록을 반환합니다 — Get devices for a HA platform.

        center.py / controller.py 와 동일한 시그니처를 노출해 climate.py,
        binary_sensor.py 등의 플랫폼이 게이트웨이별 분기 없이 ``hub.api`` 를
        그대로 호출할 수 있도록 합니다.

        Mirrors the center.py / controller.py method so the platform setup
        callbacks can call ``hub.api.get_devices_from_domain(...)`` regardless
        of which gateway is active.

        플랫폼이 준비되기 전에 첫 폴링 응답이 도착한 장치도 돌려줍니다.
        v1.4.19 까지는 이미 엔티티가 된 장치만 돌려줘서 (게다가 플랫폼 설정이
        그 목록을 막 비운 직후라 항상 빈 목록), 그런 장치는 다음 폴링까지
        엔티티가 없었습니다. 모든 방이 꺼져 있으면 온도조절기는 30분 동안
        '사용 불가' 였습니다.

        Also returns devices whose first poll reply arrived before the
        platform was set up. Up to v1.4.19 this listed only devices that
        already had an entity, and the platform had just emptied that list,
        so it always came back empty: such devices got no entity until the
        next poll, which for thermostats with every room off meant 30
        minutes unavailable.
        """
        return [
            device for device in self.devices.values() if device.domain == domain
        ]

    # ------------------------------------------------------------------
    # 장치 클래스별 폴링 — Per-device-class polling
    # ------------------------------------------------------------------

    async def _poll_all(self) -> None:
        """모든 장치 클래스를 동시에 갱신합니다 — Poll every class concurrently."""
        coros: list[Any] = []
        polled_rooms: list[int] = []
        self._poll_cycle += 1
        now = time.monotonic()
        for cls in DEVICE_CLASSES.values():
            # 백오프 중인 클래스는 재시도 시점까지 건너뜁니다 — skip a backed-off
            # class until its next probe cycle comes round.
            if self._poll_cycle < self._class_next_probe.get(cls.key, 0):
                continue
            if cls.room_scoped or cls.key == "temper":
                # 난방은 객실별 unit_num 으로 처리 — Heat is per-room via unit_num.
                for n in ROOM_PROBE_RANGE:
                    if not self._room_exists.get((cls.key, n), True):
                        continue
                    if self._poll_cycle < self._class_next_probe.get((cls.key, n), 0):
                        continue
                    # 난방은 방마다 따로 묻습니다: 켜진 방은 5분, 꺼진 방은
                    # 30분. v1.4.19 까지는 한 방만 켜져 있어도 모든 방을 5분마다
                    # 물었습니다.
                    # Thermostats are asked room by room: 5 minutes for a room
                    # that is heating, 30 for one that is off. Up to v1.4.19
                    # one heating room made every room get asked every 5.
                    if cls.key == "temper":
                        if now < self._temper_room_next.get(n, 0.0):
                            continue
                        polled_rooms.append(n)
                    coros.append(self._fetch_class(cls, room=n))
            else:
                coros.append(self._fetch_class(cls))

        self._log_gather_errors(
            "status", await asyncio.gather(*coros, return_exceptions=True)
        )
        for n in polled_rooms:
            key = ("temper", n)
            if key not in self._class_ever_ok:
                # 아직 응답하지 않은 방은 다음 폴링에서 다시 묻습니다. v1.4.18
                # 까지는 시작 직후 한 방이 실패하면 그 온도조절기가 30분 동안
                # '사용 불가' 였습니다. 끝내 응답하지 않는 방은 방별 백오프가
                # 따로 늘립니다 (_fetch_class 참고).
                # A room that has not answered yet is asked again on the next
                # poll. Up to v1.4.18 a room that failed once at startup stayed
                # unavailable for 30 minutes. Rooms that never answer back off
                # per room, see _fetch_class.
                self._temper_room_next[n] = 0.0
            else:
                self._temper_room_next[n] = now + (
                    THERMOSTAT_POLL_SECONDS
                    if self._room_heating(n)
                    else THERMOSTAT_IDLE_POLL_SECONDS
                )

    def _room_heating(self, room: int) -> bool:
        """이 방이 난방 중인가 / Is this room heating or duty-cycled?

        방금 받은 폴링 응답의 원래 모드(raw_mode)로 판단합니다. 듀티 사이클
        프리셋이 걸린 방은 OFF 구간에도 난방 중으로 칩니다.

        Judged from the raw mode of the latest poll reply. A room on a
        duty-cycle preset counts as heating even during its off phase.
        """
        if self.duty_cycle.has_preset(room):
            return True
        suffix = f"_temper_{room}"
        for device_id, device in self.devices.items():
            state = device.info.state
            if device_id.endswith(suffix) and isinstance(state, dict):
                return state.get("raw_mode") in ("on", "heat")
        return False

    def _wake_thermostat_poll(self, room: int) -> None:
        """HA 에서 방 난방을 조작하면 그 방만 5분 간격으로 복귀 / Back to the
        5 minute poll for one room after a thermostat command from HA."""
        self._temper_room_next[room] = min(
            self._temper_room_next.get(room, 0.0),
            time.monotonic() + THERMOSTAT_POLL_SECONDS,
        )

    async def _poll_energy(self) -> None:
        """에너지 카테고리 전체를 갱신합니다 / Refresh every energy category.

        장치 폴링과 분리되어 시작 시 한 번, 이후 매시 10분에만 돕니다.
        단지 서버는 검침값을 매시 7분쯤 한 번 올리므로, 30초마다 묻던 예전
        방식은 하루 약 14,400건의 요청 거의 전부가 같은 값을 다시 받아왔습니다.

        Runs once at start and then at ENERGY_POLL_MINUTE past each hour,
        separate from the device poll. The complex server posts new
        readings about 7 minutes past the hour, so polling them every 30 s
        sent about 14,400 requests a day that nearly all returned the same
        numbers.
        """
        self._log_gather_errors(
            "energy",
            await asyncio.gather(
                *(self._fetch_energy(kind) for kind in ENERGY_CATEGORIES),
                return_exceptions=True,
            ),
        )

    def _log_gather_errors(self, kind: str, results: list[Any]) -> None:
        """gather 가 삼킨 오류를 남겨요 / Log errors that gather swallowed.

        ``return_exceptions=True`` 는 오류를 결과로 돌려줄 뿐 아무것도 남기지
        않아요. v1.4.26 까지는 그래서 #3 의 디코딩 오류가 로그에도 진단에도
        보이지 않았어요.
        ``return_exceptions=True`` hands errors back as results and logs
        nothing, which is how the decode error in #3 stayed invisible in
        both the log and diagnostics up to v1.4.26.
        """
        for result in results:
            if isinstance(result, Exception):
                LOGGER.warning(
                    "%s 폴링 오류 / %s poll error: %s",
                    kind, kind, _describe(result),
                    exc_info=result,
                )
                self._note(kind, result="exception", error=_describe(result))

    # ------------------------------------------------------------------
    # 진단 기록 / Diagnostics records (v1.4.23)
    # ------------------------------------------------------------------

    def _note(self, kind: str, **fields: Any) -> None:
        """최근 요청 기록에 한 줄 추가 / Append one event to the recent log."""
        event: dict[str, Any] = {
            "time": datetime.now().isoformat(timespec="seconds"),
            "kind": kind,
        }
        event.update({k: v for k, v in fields.items() if v is not None})
        self._diag("_events", lambda: deque(maxlen=300)).append(event)

    def _diag(self, name: str, factory: Callable[[], Any]) -> Any:
        """진단 기록을 필요할 때 만듭니다 / Create a diagnostics record on use.

        테스트는 ``__init__`` 없이 객체를 만들기도 해서 미리 있다고 가정하지
        않습니다. Tests build the object without ``__init__``, so don't assume.
        """
        value = self.__dict__.get(name)
        if value is None:
            value = self.__dict__[name] = factory()
        return value

    @staticmethod
    def _result_label(result: str | None, body: str | None) -> str:
        """``result`` 가 없을 때의 이유 / Why there is no ``result``."""
        if result is not None:
            return result
        if body is None:
            return "no_reply"
        if not body.strip():
            return "empty"
        return "unparsed"

    def _note_status(
        self,
        kind: str,
        cls_key: str,
        room: int | None,
        result: str | None,
        root: ET.Element | None,
        body: str | None,
    ) -> None:
        """상태 조회 결과를 장치별 표와 기록에 남깁니다 / Record a status reply."""
        key = cls_key if room is None else f"{cls_key}:{room}"
        rows = len(root.findall(".//status_info")) if root is not None else 0
        label = self._result_label(result, body)
        now = datetime.now().isoformat(timespec="seconds")
        last_status = self._diag("_last_status", dict)
        previous = last_status.get(key, {})
        last_status[key] = {
            "result": label,
            "rows": rows,
            "at": now,
            "last_ok": now if result == RESULT_OK else previous.get("last_ok"),
        }
        if result != RESULT_OK and body:
            self._diag("_last_bad_reply", dict)[key] = body[:400]
        self._note(kind, cls=cls_key, room=room, result=label, rows=rows)

    def diagnostics_snapshot(self) -> dict[str, Any]:
        """진단과 문제 신고용 상태 / State for diagnostics and problem reports.

        가리기 전의 값입니다. ``diagnostics.py`` 가 내보내기 전에 가립니다.
        Unscrubbed; ``diagnostics.py`` scrubs it before it leaves.
        """

        def key_str(key: str | tuple[str, int]) -> str:
            return key if isinstance(key, str) else f"{key[0]}:{key[1]}"

        status: dict[str, dict[str, Any]] = {}
        for key, entry in self._diag("_last_status", dict).items():
            probe = key if ":" not in key else (key.split(":")[0], int(key.split(":")[1]))
            status[key] = {
                **entry,
                "ever_ok": probe in self._class_ever_ok,
                "fail_streak": self._class_fatal_streak.get(probe, 0),
                "backed_off": probe in self._class_backed_off,
                "next_probe_cycle": self._class_next_probe.get(probe),
            }
        return {
            "kind": "iparkapp",
            "site": {
                "sitecode": self.site.get("sitecode"),
                "sitename": self.site.get("sitename"),
            },
            "login": getattr(self, "_last_login", None),
            "poll_cycle": self._poll_cycle,
            "last_update_time": self.last_update_time,
            "last_session_refresh": self.last_sess_refresh,
            "refresh_failures": self._refresh_failures,
            "status": status,
            "rooms_found": sorted(key_str(k) for k, v in self._room_exists.items() if v),
            "unit_cnt": dict(self._unit_cnt),
            "backed_off": sorted(key_str(k) for k in self._class_backed_off),
            "room_sensors": {str(k): v for k, v in self.room_sensors.items()},
            "last_bad_reply": dict(self._diag("_last_bad_reply", dict)),
            "events": list(self._diag("_events", lambda: deque(maxlen=300))),
        }

    async def _fetch_class(self, cls: DeviceClass, room: int | None = None) -> None:
        """단일 장치 클래스의 상태를 가져옵니다 — Fetch one device class."""
        params: dict[str, str | int] = {
            "req_name": cls.req_name,
            "req_action": "status",
        }
        # 웹앱은 상태 조회에 req_unit_num 을 보내지 않아요 (난방 roomN 만 예외).
        # The web app sends no req_unit_num on status polls, except heating's
        # roomN (found by cleverk2000-code in web app captures, #3).
        if cls.key == "temper" and room is not None:
            params["req_unit_num"] = make_unit_id(cls, room)
        if cls.room_scoped and room is not None:
            params["req_dev_num"] = room

        # 백오프 상태의 키 / Key for the backoff bookkeeping; see __init__.
        probe_key: str | tuple[str, int] = (
            cls.key if room is None else (cls.key, room)
        )
        body = await self._request(
            cls.path,
            params,
            referer_path=REFERER_PAGES.get(cls.key, "/webapp/index.php"),
            quiet=probe_key not in self._class_ever_ok,
        )
        result, root = self._parse_xml_result(body)
        self._note_status("status", cls.key, room, result, root, body)

        if result != RESULT_OK:
            # 빈 응답도 실패로 셉니다. v1.4.16 까지는 빈 응답 한 번에 그 방을
            # 재시작 전까지 조회하지 않아, 시작 직후 한 번 빈 응답을 받은 실제
            # 온도조절기가 '사용 불가' 로 남았습니다.
            # An empty or unreadable reply counts as a failure too. Up to
            # v1.4.16 a single one dropped the room until the next restart, so
            # a real thermostat that answered blank once at startup stayed
            # unavailable.
            if result is None or result in RESULT_ERRORS_FATAL:
                # 폴링 간격을 늘립니다 — back off; see the note in __init__.
                key = probe_key
                self._class_fatal_streak[key] = (
                    self._class_fatal_streak.get(key, 0) + 1
                )
                if (
                    key not in self._class_ever_ok
                    and self._class_fatal_streak[key] >= ABSENT_CLASS_THRESHOLD
                ):
                    self._class_next_probe[key] = (
                        self._poll_cycle + ABSENT_CLASS_RETRY_CYCLES
                    )
                    # 첫 판정만 INFO — announce once, then keep the hourly
                    # re-probes quiet.
                    first_time = key not in self._class_backed_off
                    self._class_backed_off.add(key)
                    (LOGGER.info if first_time else LOGGER.debug)(
                        "%s 폴링 간격 확대: no '%s' device found (room=%s) "
                        "(%d consecutive '%s' replies, never once OK); "
                        "re-probing every %d polls instead of every poll",
                        cls.key, cls.key, room,
                        self._class_fatal_streak[key], result,
                        ABSENT_CLASS_RETRY_CYCLES,
                    )
            LOGGER.debug(
                "%s 응답=%s — fetch %s (room=%s) result=%s",
                cls.key, result, cls.key, room, result,
            )
            return

        # 한 번이라도 성공하면 백오프를 완전히 해제합니다 — a single success
        # cancels the backoff outright, so a device that comes back (or was
        # merely unlucky on startup) resumes full-rate polling immediately.
        if probe_key in self._class_backed_off:
            LOGGER.info(
                "%s 폴링 정상화: '%s' answered OK (room=%s); resuming normal polling",
                cls.key, cls.key, room,
            )
            self._class_backed_off.discard(probe_key)
        self._class_ever_ok.add(probe_key)
        self._class_fatal_streak.pop(probe_key, None)
        self._class_next_probe.pop(probe_key, None)

        # 객실 디바이스가 존재함을 표시 — Mark this room as live.
        if room is not None:
            self._room_exists[(cls.key, room)] = True

        # status_map 의 unit_cnt 를 캐시합니다 — Cache unit_cnt for later use.
        # ``unit_cnt`` 를 넘어서는 'room' 응답은 제어 가능한 방이 아니므로
        # 무시합니다 (v1.4.11 — ``_dispatch_status`` 참고).
        # Any 'room' returned beyond ``unit_cnt`` isn't a controllable room, so
        # it is ignored (v1.4.11 — see ``_dispatch_status``).
        status_map = (root or ET.Element("imap")).find(".//status_map")
        if status_map is not None and status_map.get("unit_cnt"):
            try:
                self._unit_cnt[cls.key] = int(status_map.get("unit_cnt", "0"))
            except ValueError:
                pass

        # device_number 는 항상 int — 일부 dispatcher 경로 (예: unit_cnt
        # 비교) 가 ``>`` 로 정수 비교를 하므로 호출자가 문자열을
        # 보내도 안전하도록 정규화합니다. ``room`` 은 ROOM_PROBE_RANGE
        # (int) 에서 오는 것이 정상이지만, ``info.room`` 같은 문자열 식별자
        # 를 직접 전달하는 외부 코드도 깨지지 않게 합니다.
        # Always coerce device_number to int. Some downstream paths
        # (e.g. the unit_cnt comparison at _dispatch_status)
        # use ``>`` against the cached integer unit_cnt — a string caller
        # would crash with ``'>' not supported between str and int``.
        # The normal call site uses ROOM_PROBE_RANGE (int) so this is a
        # defensive no-op in production; external callers (tests / future
        # integrations) are now safe to pass either type.
        try:
            device_number = int(room) if room is not None else 1
        except (TypeError, ValueError):
            LOGGER.warning(
                "_fetch_class: non-numeric room %r — defaulting device_number=1",
                room,
            )
            device_number = 1
        for info in (root or ET.Element("imap")).findall(".//status_info"):
            unit_num = info.get("unit_num", "")
            unit_status = info.get("unit_status", "")
            self._dispatch_status(cls, device_number, unit_num, unit_status, info)

    def _dispatch_status(
        self,
        cls: DeviceClass,
        device_number: int,
        unit_num: str,
        unit_status: str,
        node: ET.Element,
    ) -> None:
        """``<status_info>`` 한 개를 디바이스 모델에 반영합니다 — Translate one row."""
        # 엔터티 클래스 별칭 — entity-class alias for HA mapping
        alias = {
            "livinglight": "livinglight",
            "light": "light",
            "electric": "electric",
            "temper": "temper",
            "gas": "gas",
            "ventil": "ventil",
            "mode": "mode",
            "doorlock": "doorlock",
        }[cls.key]

        sub_id: str | None = None
        if cls.key == "doorlock":
            # 도어락은 세대당 하나뿐이므로 서버가 어떤 unit_num 을 돌려주든
            # ("switch1", "doorlock1", ...) 항상 같은 sub_id 로 고정합니다.
            # 그렇지 않으면 응답 형식이 바뀔 때마다 unique_id 가 달라져
            # 'unavailable' 상태의 유령 엔티티가 하나씩 쌓입니다 (v1.4.11
            # 마이그레이션이 정리하는 bestin_doorlock_1_doorlock1 이 그 예).
            #
            # One doorlock per household, so pin the sub_id regardless of
            # which unit_num spelling the server returns ("switch1",
            # "doorlock1", ...). Otherwise every change in the response
            # format mints a new unique_id and leaves the previous entity
            # stranded as an 'unavailable' ghost — exactly how the
            # bestin_doorlock_1_doorlock1 orphan that the v1.4.11 migration
            # cleans up came to exist.
            sub_id = "1"
        elif unit_num.startswith("switch"):
            sub_id = unit_num[len("switch"):]
        elif unit_num == "gas1":
            sub_id = None
        elif unit_num == "ventil":
            sub_id = None
        elif unit_num.startswith("room"):
            sub_id = None
        elif unit_num in ("null", ""):
            # away 모드는 unit_num="null" 로 응답합니다 — single-instance.
            # away mode arrives with unit_num="null" — single-instance device.
            sub_id = None
        else:
            sub_id = unit_num or None

        # 기본적으로는 정규화된 boolean/문자열 — Default: normalised value.
        value: Any = normalize_status(unit_status)
        if cls.key == "electric":
            # 일부 단지의 콘센트는 "unset/on" 처럼 대기전력 차단/전원 두 값을
            # 함께 보내요. 오른쪽이 전원이에요.
            # Some complexes send outlets as "<standby cut>/<power>", e.g.
            # "unset/on". The right-hand part is the power (#3, found by
            # cleverk2000-code in web app captures).
            value = outlet_power(unit_status)
            if value is None:
                LOGGER.debug(
                    "알 수 없는 콘센트 상태 / Unknown outlet status "
                    "(room=%s unit=%s): %r", device_number, unit_num, unit_status,
                )
                return
        elif cls.key == "doorlock":
            # "ing" 등 모르는 값은 None (알 수 없음) 으로 둬요.
            # Unknown values such as "ing" stay None (unknown), not unlocked.
            value = value if isinstance(value, bool) else None
        # 난방은 ``mode/setpoint/current`` 형식의 슬래시 문자열입니다.
        # Heat encodes status as ``mode/setpoint/current`` joined with '/'.
        # Climate 엔티티가 읽는 키 (ATTR_HVAC_MODE 등) 와 정확히 일치해야 합니다.
        # Keys must match what the climate entity reads (ATTR_HVAC_MODE etc.)
        # otherwise climate.py raises KeyError → entity becomes unavailable.
        if cls.key == "temper":
            parts = (unit_status or "").split("/")
            mode = parts[0] if parts else ""
            try:
                setpoint = float(parts[1]) if len(parts) > 1 and parts[1] else None
            except ValueError:
                setpoint = None
            try:
                current = float(parts[2]) if len(parts) > 2 and parts[2] else None
            except ValueError:
                current = None
            value = {
                ATTR_HVAC_MODE: HVACMode.HEAT if mode in ("on", "heat") else HVACMode.OFF,
                SERVICE_SET_TEMPERATURE: setpoint,
                ATTR_CURRENT_TEMPERATURE: current,
                # 부가 정보 — auxiliary fields for our own use / debugging
                "raw_mode": mode,
                "raw_status": unit_status,
                # 듀티 사이클 프리셋 — the duty-cycle presets.
                "preset_modes": list(PRESET_MODES_DUTY),
            }
            # 듀티 사이클 활성화 시 컨트롤러에 현재 온도 + 사용자 setpoint
            # 갱신. 듀티 사이클 활성 객실은 사용자의 true setpoint 가 표시됩니다.
            # When the slow duty-cycle controller is active, push the latest
            # measured temperature into it; controlled rooms display the user's
            # true setpoint rather than the wallpad's currently-elevated echo.
            self.duty_cycle.upsert_current_temp(device_number, current)
            if setpoint is not None:
                # 벽에서 바꾼 것을 알아차려요 / Notice changes made at the wall.
                self.duty_cycle.wall_report(
                    device_number, mode in ("on", "heat"), setpoint
                )
            if device_number in self.room_sensors:
                # 매핑된 센서가 살아 있으면 그 값을 표시하고, 월패드 값은 속성으로
                # 남깁니다. Show the mapped sensor while it is live and keep the
                # wallpad's own reading as an attribute.
                value["wallpad_temperature"] = current
                value["temperature_sensor"] = self.room_sensors[device_number]
                self.duty_cycle.set_sensor_temp(
                    device_number,
                    *room_sensor_reading(
                        self.hass.states.get(self.room_sensors[device_number])
                    ),
                )
                # 센서가 조용하면 제어기가 쓰는 추정값이 보여요.
                # With the sensor quiet, the controller's estimate shows.
                sensor_temp = self.duty_cycle.room_temp(device_number)
                existing = self.devices.get(f"{BRAND_PREFIX}_temper_{device_number}")
                previous = (
                    existing.info.state.get(ATTR_CURRENT_TEMPERATURE)
                    if existing is not None and isinstance(existing.info.state, dict)
                    else None
                )
                value[ATTR_CURRENT_TEMPERATURE] = self._room_temperature(
                    sensor_temp, current, previous
                )
            room_state = self.duty_cycle.get_room(device_number)
            if room_state is not None:
                value["preset_mode"] = room_state.preset
                # 컨트롤러 텔레메트리 — climate.py 가 속성으로 보여 줘요.
                # 'none' 프리셋에서는 키가 없어요.
                # Controller telemetry for climate.py's attributes; absent
                # on the 'none' preset.
                telemetry = self.duty_cycle.telemetry(device_number)
                if telemetry:
                    value.update(telemetry)
                if self.duty_cycle.has_preset(device_number):
                    value[SERVICE_SET_TEMPERATURE] = room_state.user_setpoint
            else:
                value["preset_mode"] = PRESET_NONE
            # 'unit_cnt' 를 초과하는 방 번호는 제어 가능한 온도조절기가
            # 아닙니다. v1.4.3~v1.4.10 은 이 값을 'Heating supply' 센서로
            # 노출했지만, 그것은 어디까지나 추측이었습니다 — 실사용 기기에서
            # 63 °C 에 고정된 채 며칠간 한 번도 움직이지 않는 것이 확인되어
            # v1.4.11 에서 노출을 중단합니다. 상수를 센서로 포장하는 것보다
            # 아예 없는 편이 낫습니다. 값 자체는 debug 로그로만 남깁니다.
            #
            # Rooms beyond ``status_map.unit_cnt`` aren't controllable
            # thermostats. v1.4.3–v1.4.10 surfaced this as a "Heating supply"
            # sensor, but that reading was only ever a guess at what the
            # wallpad means by it — and on real hardware it stays pinned at a
            # constant 63 °C for days on end. v1.4.11 stops exposing it: a
            # constant dressed up as a sensor is worse than no sensor. The
            # value is still logged at debug level for anyone investigating.
            unit_cnt = self._unit_cnt.get("temper")
            if unit_cnt and device_number > unit_cnt:
                # 다음 폴링부터는 이 방을 아예 조회하지 않습니다. 값을 버리기만
                # 하면 30 초마다 쓸모없는 요청과 로그가 계속 쌓입니다.
                # Stop fetching this room at all from the next cycle. Merely
                # dropping the value still cost one request and one log line
                # every 30 s (~600 a day) for a row we never use.
                first_time = self._room_exists.get(("temper", device_number)) is not False
                self._room_exists[("temper", device_number)] = False
                if first_time:
                    LOGGER.debug(
                        "제어 불가 난방 값 무시 — ignoring uncontrollable heat row "
                        "(room %s > unit_cnt %s): raw=%r current=%r; "
                        "this room will no longer be polled",
                        device_number,
                        unit_cnt,
                        unit_status,
                        current,
                    )
                return

        # 환기팬은 dict 형태로 펼쳐 fan.py 가 speed 슬라이더와 preset 드롭다운을
        # 정상 표시하도록 합니다 (center.py:597-603 와 같은 shape). v1.4.5 까지
        # 는 normalize_status() 가 반환한 bool/문자열을 그대로 넘겨, 모든 iparkapp
        # 사용자의 fan 엔티티가 power-only 로 작동했습니다 (서버는 low/mid/high
        # 를 지원함에도). NV preset 은 RS-485 전용 개념이므로 미설정.
        # Reshape ventil status to the dict layout fan.py expects so the speed
        # slider works (matches center.py:597-603). Up to v1.4.5 we passed
        # bare bool/string from normalize_status, leaving every iparkapp ventil
        # entity stuck on/off-only despite the server supporting "low"/"mid"/
        # "high". Natural-ventilation preset is RS-485-only so we don't expose
        # ATTR_PRESET_MODE/MODES here — that keeps PRESET_MODE feature off.
        # 외출(away) 모드 — server reports "normal" / "unoccupied".
        # normalize_status() already maps "unoccupied" → True, but "normal"
        # is not in its truth table and falls through unchanged. Pin both
        # explicitly so the binary_sensor sees a clean bool.
        if cls.key == "mode":
            raw = (unit_status or "").strip().lower()
            value = raw == "unoccupied"

        if cls.key == "ventil":
            raw = (unit_status or "").strip().lower()
            if raw == "middle":
                raw = "mid"
            is_off = raw in ("off", "")
            current_speed = raw if raw in {"low", "mid", "high"} else "off"
            value = {
                ATTR_STATE: not is_off,
                WIND_SPEED: current_speed,
                "speed_list": [SPEED_STR_LOW, SPEED_STR_MEDIUM, SPEED_STR_HIGH],
                # HA fan.state_attributes 가 PRESET_MODE feature 와 무관하게
                # ``self.preset_mode`` 를 항상 호출하므로 None 으로 미리 채워
                # KeyError 를 방지합니다 (center.py:602 와 동일 패턴).
                # HA's fan.state_attributes always reads ``self.preset_mode``
                # regardless of whether PRESET_MODE feature is advertised, so
                # populate the key with None up front to avoid KeyError
                # (matches center.py:602).
                ATTR_PRESET_MODE: None,
            }

        self._set_device(alias, device_number, sub_id, value)

    # ------------------------------------------------------------------
    # 에너지 모니터링 — Energy monitoring
    # ------------------------------------------------------------------

    async def _fetch_energy(self, kind: str) -> None:
        """``getEnergyAvr_monthly_{kind}.php`` 를 가져와 센서로 노출합니다.
        Fetch the monthly-average JSON for ``kind`` and expose two sensors per
        category (my-home and complex-average for the latest month)."""
        now = datetime.now()
        months = []
        for off in (2, 1, 0):
            year = now.year
            month = now.month - off
            while month <= 0:
                year -= 1
                month += 12
            months.append(f"{year:04d}-{month:02d}")

        params = {"eDate": months[0], "eDate2": months[1], "eDate3": months[2]}
        url = ENERGY_PATH_TEMPLATE.format(kind=kind)
        body = await self._request(
            url, params, referer_path="/webapp/energyView.php"
        )
        if not body or not body.strip().startswith("["):
            self._note("energy", cls=kind, result="no_reply" if body is None else "not_json")
            if body:
                self._diag("_last_bad_reply", dict)[f"energy:{kind}"] = body[:400]
            return
        try:
            payload = json.loads(body)
        except ValueError as ex:
            LOGGER.debug("에너지 JSON 파싱 실패 — Energy JSON parse failed: %s", ex)
            self._note("energy", cls=kind, result="bad_json", error=str(ex))
            return
        self._note("energy", cls=kind, result="ok", rows=len(payload) if isinstance(payload, list) else None)

        # ENERGY_CATEGORIES[kind] holds bilingual labels — surfaced in docs
        # rather than entity attributes (HA users can rename the sensor).
        for series in payload:
            name = series.get("name", "")
            data = series.get("data", [])
            if not data:
                continue
            value = latest_energy_reading(data)
            if value is None:
                # 단지 검침 서버가 값을 올리지 않는 상태입니다. 0 으로
                # 기록하지 않고 '알 수 없음' 으로 둡니다 —
                # ``latest_energy_reading`` 주석 참고.
                # The complex's metering backend is publishing nothing; leave
                # the sensor Unknown rather than recording a false zero. See
                # ``latest_energy_reading``.
                LOGGER.debug(
                    "에너지 미검침 — no %s reading published for %r: %r",
                    kind, name, data,
                )
            # 시리즈 이름으로 '나의 세대' / '전체 평균' 구분
            # Differentiate "my home" vs "complex average" by series name.
            scope = "mine" if "나의" in name or "my" in name.lower() else "avg"
            sub_id = f"{scope}_{kind.lower()}"
            self._set_device("energy", 1, sub_id, value)

    # ------------------------------------------------------------------
    # 명령 송신 — Command dispatch (called by HA entity platforms)
    # ------------------------------------------------------------------

    @callback
    async def enqueue_command(
        self, device_id: str, value: Any, **kwargs: dict | None
    ) -> None:
        """HA → 월패드 제어 명령 — Translate an HA command into a wallpad request."""
        parts = device_id.split("_")
        device_type = parts[1]
        room_id = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 1

        sub_type: str | None = None
        pos_id: int = 0
        if len(parts) > 3:
            if parts[3].isdigit():
                pos_id = int(parts[3])
            else:
                sub_type = parts[3]
        if len(parts) > 4 and parts[4].isdigit():
            pos_id = int(parts[4])
        if kwargs:
            sub_type, value = next(iter(kwargs.items()))

        # 도어락은 제어 불가 — Doorlock is read-only in the app.
        if device_type == "doorlock":
            LOGGER.warning(
                "도어락은 제어할 수 없습니다 — Doorlock control is not supported by the app."
            )
            return

        if device_type not in DEVICE_CLASSES:
            LOGGER.warning(
                "지원되지 않는 장치 유형 — Unsupported device type for control: %s",
                device_type,
            )
            return

        # 온도조절기는 표준 HA preset_mode 와 setpoint 양쪽을 수용합니다.
        # Thermostat: accept both standard HA preset_mode and setpoint changes.
        if device_type == "temper":
            self._wake_thermostat_poll(room_id)
            preset = _extract_preset_mode(kwargs)
            temper_id = f"{BRAND_PREFIX}_temper_{room_id}"
            before = self._snapshot_state(temper_id)
            if preset is not None:
                profile = self.duty_cycle.set_preset(room_id, preset)
                # 즉시 UI 반영 — optimistic update for snappy preset feedback.
                self._optimistic_temper_state(room_id, preset_mode=preset)
                # passthrough preset (none) → 서버에 직접 setpoint+모드 송신
                # 'none' preset → push canonical setpoint straight to server
                if not profile.active:
                    ok = await self.send_temper_raw_command(
                        room_id, f"on/{profile.canonical_setpoint_c:g}"
                    )
                    self._check_accepted(ok, temper_id, before, "temper")
                return

            # OFF 감지 — climate.py 가 "off/<temp>" 를 보낼 때 setpoint 추출
            # 후 'on/' 으로 송신하던 v1.4.2 까지의 버그 수정. 명시적 OFF 인
            # 경우 off/{temp} 그대로 서버에 보내고 HA 엔티티는 즉시 OFF 로 표시.
            # OFF detection — fixes v1.4.2 bug where climate.py's "off/<temp>"
            # payload was unwrapped and re-sent as "on/<temp>", silently
            # ignoring the OFF intent. Send off/{temp} verbatim and flip the
            # HA entity to OFF immediately.
            raw_room = kwargs.get("room") if kwargs else None
            if isinstance(raw_room, str) and raw_room.lower().startswith("off/"):
                target = _extract_temper_setpoint(value, kwargs)
                if target is None:
                    room_state = self.duty_cycle.get_room(room_id)
                    target = (
                        room_state.user_setpoint
                        if room_state is not None
                        else 22.0
                    )
                # OFF 는 프리셋을 쉬게 해요. 켜면 다시 돌아요. 프리셋이 걸린
                # 방은 월패드 설정 온도를 그대로 실어 보내요.
                # OFF pauses the preset; turning the room on resumes it. A room
                # on a preset carries the wall setpoint unchanged.
                temp = self.duty_cycle.command_temp(room_id, target)
                if (
                    self.duty_cycle.has_preset(room_id)
                    and not self.duty_cycle.is_active_for(room_id)
                ):
                    self.duty_cycle.set_setpoint(room_id, target)
                self.duty_cycle.turn_off(room_id, target)
                self._optimistic_temper_state(room_id, **{ATTR_HVAC_MODE: HVACMode.OFF})
                ok = await self.send_temper_raw_command(room_id, f"off/{temp:g}")
                self._check_accepted(ok, temper_id, before, "temper")
                return

            target = _extract_temper_setpoint(value, kwargs)
            if target is not None:
                # HEAT 명령 — optimistic update + setpoint 반영.
                # HEAT command — push optimistic HVAC=HEAT and the new setpoint.
                self._optimistic_temper_state(
                    room_id,
                    **{
                        ATTR_HVAC_MODE: HVACMode.HEAT,
                        SERVICE_SET_TEMPERATURE: target,
                    },
                )
                room_state = self.duty_cycle.get_room(room_id)
                if room_state is not None and self.duty_cycle.is_active_for(room_id):
                    # 듀티 사이클 활성 — 컨트롤러에만 보관, 다음 tick 에서 적용
                    # Duty-cycle active — store in controller; next tick applies.
                    self.duty_cycle.set_setpoint(room_id, target)
                    return
                # 쉬던 프리셋은 다시 돌아요 / A paused preset resumes.
                if self.duty_cycle.resume(room_id, target):
                    return
                # 듀티 사이클 비활성 — 서버에 직접 송신 (기존 동작)
                # Duty-cycle inactive — pass straight through to the server.
                self.duty_cycle.set_setpoint(room_id, target)
                ok = await self.send_temper_raw_command(room_id, f"on/{target:g}")
                self._check_accepted(ok, temper_id, before, "temper")
                return

        cls = DEVICE_CLASSES[device_type]

        # 환기팬 명령은 항상 unit_pattern="ventil" 을 사용해야 합니다 (서버는
        # ``req_unit_num=set_percentage1`` 같은 합성된 키를 인식하지 못함). HA
        # 의 fan 엔티티가 ``set_percentage="low"`` 처럼 보내든 ``"on"`` 같은
        # positional 값을 보내든, ctrl_action 으로 모두 정상 변환됩니다.
        # The ventil endpoint always wants ``req_unit_num="ventil"`` —
        # synthesised keys like ``"set_percentage1"`` get rejected. fan.py
        # may call ``enqueue_command(set_percentage="low")`` (the percentage
        # has been pre-translated to a speed string in fan.py:async_set_
        # percentage) or ``enqueue_command("on" / "off")``; in both cases
        # we forward whichever value we have as the ctrl_action.
        if device_type == "ventil":
            ventil_id = f"{BRAND_PREFIX}_ventil_1"
            before = self._snapshot_state(ventil_id)
            self._optimistic_state(ventil_id, _predict_ventil_state(value))
            ok = await self._request_control(cls, "ventil", value, room_id)
            self._check_accepted(ok, ventil_id, before, "ventil")
            return

        unit_id = (
            f"{sub_type}{pos_id or room_id}"
            if sub_type
            else (cls.unit_pattern if cls.unit_pattern and "{n}" not in cls.unit_pattern
                  else make_unit_id(cls, pos_id or room_id))
        )
        # 기타 장치는 bool / 단순 문자열 상태이므로 명령 값을 그대로 적용해
        # 클릭→화면 갱신 지연을 ~1.7 s HTTP RTT 에서 <50 ms 로 단축합니다.
        # ``_request_control`` 이 응답 echo 로 진실값을 한 번 더 덮어쓰므로
        # 잘못된 optimism 도 자동 보정됩니다.
        # Other devices (lights, switches, gas) carry bool/string state. Apply
        # the command's predicted post-state so HA UI flips in <50 ms instead
        # of the ~1.7 s server round-trip; ``_request_control``'s echo path
        # corrects any bad guess on the response.
        predicted = _predict_scalar_state(value)
        full_id = (
            f"{BRAND_PREFIX}_{device_type}_{room_id}"
            + (f"_{pos_id}" if pos_id else "")
        )
        before = self._snapshot_state(full_id)
        if predicted is not None:
            self._optimistic_state(full_id, predicted)
        ok = await self._request_control(cls, unit_id, value, room_id)
        self._check_accepted(ok, full_id, before, device_type)

    def _check_accepted(
        self, ok: bool, full_device_id: str, previous: Any, device_type: str
    ) -> None:
        """거부되면 되돌리고 오류를 보여 줘요 / On rejection, revert and raise.

        예전에는 스위치가 바뀌었다가 다음 응답에서 조용히 돌아갔어요. 이제
        바로 되돌리고 HA 화면에 오류를 띄워요 (#3, cleverk2000-code 제안).
        The switch used to flip and then silently flip back on the next
        poll. Now it reverts at once and HA shows an error (#3, suggested by
        cleverk2000-code).
        """
        if ok:
            return
        self._revert_state(full_device_id, previous)
        from homeassistant.exceptions import HomeAssistantError

        raise HomeAssistantError(
            f"서버가 {device_type} 명령을 거부했어요 / "
            f"The server rejected the {device_type} command"
        )

    async def send_temper_raw_command(self, room: int, ctrl_action: str) -> bool:
        """듀티 사이클 컨트롤러용 저수준 호출 — Low-level helper used by the duty-cycle controller.

        Bypasses the normal enqueue / duty-cycle-routing logic so the
        controller can send its own manipulated on/off pulses. ``ctrl_action``
        is e.g. "on/27" or "off/22" — exactly what the wallpad expects in
        ``req_ctrl_action``.
        """
        cls = DEVICE_CLASSES["temper"]
        return await self._request_control(cls, f"room{room}", ctrl_action, room)

    async def _request_control(
        self,
        cls: DeviceClass,
        unit_id: str,
        value: Any,
        room_id: int,
    ) -> bool:
        """제어 요청을 전송합니다 — Send a control request.

        서버가 받아들이면 True / True when the server accepted it.
        """
        params: dict[str, str | int] = {
            "req_name": cls.req_name,
            "req_action": "control",
            "req_unit_num": unit_id or cls.unit_pattern or "null",
            "req_ctrl_action": str(value),
        }
        if cls.room_scoped:
            params["req_dev_num"] = room_id

        body = await self._request(
            cls.path,
            params,
            referer_path=REFERER_PAGES.get(cls.key, "/webapp/index.php"),
        )
        result, root = self._parse_xml_result(body)
        self._note(
            "control",
            cls=cls.key,
            room=room_id if cls.room_scoped or cls.key == "temper" else None,
            result=self._result_label(result, body),
            unit=unit_id,
            value=str(value),
        )
        if result != RESULT_OK and body:
            self._diag("_last_bad_reply", dict)[f"control:{cls.key}"] = body[:400]

        if result == RESULT_OK:
            LOGGER.info(
                "제어 성공 — %s %s=%s OK", cls.key, unit_id, value
            )
            # 제어 응답은 최신 상태를 그대로 포함하므로 직접 반영합니다.
            # The control response already echoes the post-state — apply it
            # directly instead of polling again (avoids a UI race where the
            # wallpad hasn't yet propagated the new state to a separate read).
            device_number = room_id if cls.room_scoped or cls.key == "temper" else 1
            for info in (root or ET.Element("imap")).findall(".//status_info"):
                self._dispatch_status(
                    cls,
                    device_number,
                    info.get("unit_num", ""),
                    info.get("unit_status", ""),
                    info,
                )
            return True
        LOGGER.warning(
            "제어 실패 — %s %s=%s result=%s", cls.key, unit_id, value, result,
        )
        return False

    def _snapshot_state(self, full_device_id: str) -> Any:
        """즉시 반영 전 상태 / The state before an optimistic update."""
        device = self.devices.get(full_device_id)
        return None if device is None else device.info.state

    def _revert_state(self, full_device_id: str, previous: Any) -> None:
        """거부된 명령의 즉시 반영을 되돌려요 / Undo a rejected optimistic update."""
        device = self.devices.get(full_device_id)
        if device is None or previous is None:
            return
        device.info.state = previous
        device.update_callbacks()


def _predict_scalar_state(value: Any) -> Any:
    """제어 명령으로부터 다음 bool/문자열 상태 예측 — Predict the post-state
    of a non-temper, non-ventil device from the outgoing command value.

    Used by ``enqueue_command`` to push an optimistic update before the
    network round-trip. Returns ``None`` when we can't safely guess (the
    server's echo will then fill in within ~1.7 s).

    Mapping mirrors ``normalize_status`` in iparkapp_const so the optimistic
    write matches what the server would echo back.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        v = value.strip().lower()
        if v in ("on", "open", "set", "unoccupied"):
            return True
        if v in ("off", "closed", "close", "unset", "occupied"):
            return False
        # smartlight 등 dict 형 명령은 예측을 시도하지 않음 — return None
        return None
    return None


def _predict_ventil_state(value: Any) -> dict[str, Any]:
    """환기팬 상태 예측 — Predict the post-state dict for a ventil command.

    fan.py 가 ``"on"``/``"off"`` 또는 ``"low"``/``"mid"``/``"high"`` 를 보냅
    니다 (set_percentage 가 미리 speed string 으로 변환됨). 우리는 그에 따라
    iparkapp.dispatch_status 가 만드는 것과 같은 모양의 dict 를 만듭니다.
    """
    raw = (str(value) if value is not None else "").strip().lower()
    if raw == "middle":
        raw = "mid"
    is_on = raw in ("on", "low", "mid", "high")
    current_speed = raw if raw in ("low", "mid", "high") else (
        "low" if is_on else "off"
    )
    return {
        ATTR_STATE: is_on,
        WIND_SPEED: current_speed,
        "speed_list": [SPEED_STR_LOW, SPEED_STR_MEDIUM, SPEED_STR_HIGH],
        ATTR_PRESET_MODE: None,
    }


def _extract_preset_mode(kwargs: dict | None) -> str | None:
    """climate.py 가 보낸 preset_mode 인자를 추출 — Pull preset_mode out of kwargs.

    The shared climate entity calls ``enqueue_command(preset_mode="...")``.
    """
    if not kwargs:
        return None
    return kwargs.get("preset_mode") or kwargs.get("preset")


def _extract_temper_setpoint(value: Any, kwargs: dict | None) -> float | None:
    """climate.py 에서 보낸 setpoint 를 어떤 형태로든 추출 — Pull a setpoint
    out of whatever shape climate.py sent us.

    The shared ``climate.py`` may pass either:
      - ``room="on/22"`` or ``room="on/22/26"`` — slash-joined string
      - ``set_temperature=22.0`` — numeric kwarg
    """
    candidates: list[Any] = []
    if kwargs:
        for k, v in kwargs.items():
            if k in ("room", "set_temperature", SERVICE_SET_TEMPERATURE):
                candidates.append(v)
    candidates.append(value)
    for cand in candidates:
        if isinstance(cand, (int, float)):
            return float(cand)
        if isinstance(cand, str) and "/" in cand:
            parts = cand.split("/")
            if len(parts) >= 2:
                try:
                    return float(parts[1])
                except ValueError:
                    pass
        if isinstance(cand, str):
            try:
                return float(cand)
            except ValueError:
                continue
    return None


# 디렉터리 조회 헬퍼는 config_flow 에서 사용합니다.
# Directory-lookup helper used by config_flow (kept here to share the URL
# constant and to avoid pulling aiohttp into config_flow.py).


async def fetch_directory(session: aiohttp.ClientSession) -> list[dict[str, str]]:
    """단지 목록을 가져옵니다 — Fetch the i-parklife.com complex directory.

    Returns a list of normalised dicts. Empty list on any error so the config
    flow can fall back to manual IP entry.
    """
    from .iparkapp_const import DIRECTORY_URL

    out: list[dict[str, str]] = []
    try:
        async with session.get(
            DIRECTORY_URL, timeout=aiohttp.ClientTimeout(total=10)
        ) as resp:
            resp.raise_for_status()
            body = await resp.text()
    except aiohttp.ClientError as ex:
        LOGGER.warning("디렉터리 조회 실패 / Directory fetch failed: %s", _describe(ex))
        return out

    try:
        root = ET.fromstring(body)
    except ET.ParseError as ex:
        LOGGER.warning("디렉터리 XML 파싱 실패 / Directory XML parse failed: %s", _describe(ex))
        return out

    for item in root.findall("item"):
        out.append(
            {
                "sitecode": (item.findtext("SITECODE") or "").strip(),
                "sitename": (item.findtext("SITENAME") or "").strip(),
                "ip": (item.findtext("NETW_ADDR") or "").strip(),
                "weather": (item.findtext("SITEWEATHER") or "").strip(),
                "lat": (item.findtext("LAT") or "").strip(),
                "lng": (item.findtext("LNG") or "").strip(),
            }
        )
    return out
