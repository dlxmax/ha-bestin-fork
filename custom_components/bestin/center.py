import hashlib
import base64
import asyncio
import xmltodict
import xml.etree.ElementTree as ET
import aiohttp
import json
import math
import time
from collections import deque

from datetime import date, datetime, timedelta
from typing import Any, Callable

from homeassistant.components.climate.const import (
    SERVICE_SET_TEMPERATURE,
    ATTR_HVAC_MODE,
    ATTR_PRESET_MODE,
    ATTR_CURRENT_TEMPERATURE,
    HVACMode,
)
from homeassistant.components.light import ColorMode
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.const import (
    CONF_IP_ADDRESS,
    CONF_USERNAME,
    CONF_PASSWORD,
    CONF_UUID,
    CONF_SCAN_INTERVAL,
    CONF_URL,
    ATTR_STATE,
    WIND_SPEED,
)

from .const import (
    LOGGER,
    DOMAIN,
    BRAND_PREFIX,
    SMART_HOME_1,
    CONF_SESSION,
    DEFAULT_SCAN_INTERVAL,
    FEATURE_STATUS_RETRY_SECONDS,
    SESSION_REFRESH_RETRY_SECONDS,
    READ_BACKOFF_SECONDS,
    READ_BACKOFF_THRESHOLD,
    SPEED_STR_LOW,
    SPEED_STR_MEDIUM,
    SPEED_STR_HIGH,
    MAIN_DEVICES,
    CENTER_PLATFORM_MAP,
    CENTER_V2_PLATFORM_MAP,
    PLATFORM_SIGNAL_MAP,
    DeviceProfile,
    DeviceInfo,
    V2_API_KEY,
    V2_LOGIN_BODY,
    V2_LOGIN_URL,
    V2_USER_AGENT,
    CONF_V2_ACCOUNT_ID,
    CONF_V2_ACCOUNT_PASSWORD,
    CONF_V2_ACCOUNT_URL,
    V2_ACCOUNT_REFRESH_MINUTES,
    V2_DEVICE_ALIAS,
    V2_LOBBY_APP_NAME,
    V2_LOBBY_DOORS_PATH,
    V2_SITE_PATH,
    V2_ENERGY_PATH,
    V2_ENERGY_DAILY_PATH,
    V2_ENERGY_DAILY_BACKFILL,
    V2_ENERGY_DAILY_RECENT,
    V2_ENERGY_KINDS,
    V2_ENERGY_COMPLEX_AVG_KINDS,
    ENERGY_FRIENDLY_LABELS,
    V2_CARS_PATH,
    V2_CAR_EVENTS,
    CONF_CAR_POLL,
    CAR_POLL_OFF,
    CAR_POLL_FAST,
    CAR_POLL_MODES,
    DEFAULT_CAR_POLL,
    CONF_ENERGY_READS,
    DEFAULT_ENERGY_READS,
    ENERGY_DAILY_HOUR,
    ENERGY_DAILY_RETRIES,
    ENERGY_READS_DAILY,
    ENERGY_READS_MODES,
    CAR_FAST_POLL_SECONDS,
    CAR_FAST_LIMIT,
    CAR_REGULAR_LIMIT,
)
from .v2_account import v2_account_login
from .notify import async_clear_unavailable, async_notify_unavailable
from .iparkapp_const import (
    ENERGY_POLL_MINUTE,
    ROOM_PROBE_RANGE,
    DEFAULT_V2_SCAN_INTERVAL,
    CONF_FREQUENT_READS,
    CONF_SKIP_READS,
    CONF_FREQUENT_MINUTES,
    DEFAULT_FREQUENT_MINUTES,
    FREQUENT_MINUTES_RANGE,
    THERMOSTAT_IDLE_POLL_SECONDS,
    THERMOSTAT_POLL_SECONDS,
    room_temp_sensor_key,
    CONF_DUTY_MIN_REST,
    CONF_DUTY_PULSE_ORDER,
    night_setback_from_options,
    slab_upkeep_from_options,
    room_night_pulses,
    CONF_BOOST_MINUTES,
    room_valve_open_minutes,
)
from .daily_stats import async_import_electricity, daily_electricity
from .room_sensor import (
    room_sensor_reading,
    room_temperature,
    seed_room_history,
)
from .duty_cycle import (
    PRESET_MODES_DEFAULT,
    PRESET_MODES_DUTY,
    PRESET_NONE,
    DutyCycleController,
    preset_setpoint,
)

# 듀티 사이클 상태를 climate 속성으로 보여 주는 키 / Duty-cycle keys shown
# as climate attributes (the same keys as on the iPark app route).
DUTY_CYCLE_KEYS = (
    "duty_cycle_valve_open_s", "duty_cycle_rest_s", "duty_cycle_pct", "duty_cycle_phase",
    "duty_cycle_night_setback", "duty_cycle_upkeep", "duty_cycle_wallpad_offset",
    "duty_cycle_sensor_quiet_min", "duty_cycle_control_temp",
    "duty_cycle_trim", "duty_cycle_boost_until",
    "duty_cycle_wall_setpoint", "duty_cycle_wall_setpoint_low",
)

# 상태 읽기 사이 간격(초)이에요. 시작할 때 한꺼번에 보내면 단지 서버가
# result:fail 을 돌려줬어요.
# Gap between status reads, in seconds. A burst at startup got result:fail
# from the complex server.
READ_GAP_SECONDS = 1.0

# 온도조절기와 자주 읽는 기기의 차례를 이 간격으로 확인해요. 요청은 차례가
# 된 것만 보내요.
# How often to check which thermostat and frequent reads are due. Only due
# reads go out.
THERMOSTAT_TICK_SECONDS = 60

# 2.0 은 방마다 30분에 한 번 읽어요 (난방 중이어도요). 듀티 사이클 방은 끈 뒤
# 확인 읽기를 한 번 더 하고, 그 읽기가 다음 차례를 30분 뒤로 미뤄요. 제어는
# 방 센서로 해서 월패드 온도 (1도 단위) 를 자주 읽어도 얻는 게 거의 없어요.
# 2.0 reads each room once every 30 min, heating or not. A duty-cycled room
# also gets the check read after each off, which pushes its next read 30 min
# out. Control runs on the room sensors, so reading the wallpad (whole
# degrees) more often gains almost nothing.
THERMOSTAT_READ_SECONDS = THERMOSTAT_IDLE_POLL_SECONDS

# 꺼진 방과, 방 센서로 듀티 사이클 중인 방은 2시간에 한 번만 읽어요. 듀티
# 사이클 방은 끌 때마다 확인 읽기가 있고, HA 에서 바꾼 방은 5분 뒤 읽어요.
# 월패드에서 바꾼 것은 그만큼 늦게 보일 수 있어요.
# Rooms that are off, and rooms duty-cycled on a room sensor, are read once
# every 2 hours. A duty-cycled room gets a check read after every off, and a
# room changed from HA is read 5 min later; a change made at the wallpad can
# show up that much later.
THERMOSTAT_QUIET_SECONDS = 7200

# '지금 새로 읽기' 버튼을 다시 누를 수 있는 간격
# How soon the "Refresh now" button works again.
REFRESH_COOLDOWN_SECONDS = 300

# 서버가 이 상태로 거절하면 (토큰, 권한, 너무 많은 요청) 모든 읽기와 명령을
# 멈추고, 다시 거절할 때마다 더 오래 기다려요 (초). 열린 밸브를 닫는 끄기만
# 기다리는 동안에도 보내요.
# When the server refuses with one of these (token, permission, too many
# requests), every read and command stops, and each refusal after the pause
# waits longer (seconds). Only the off that closes an open valve still goes
# out meanwhile.
REFUSAL_STATUSES = frozenset({401, 403, 429})
REFUSAL_HOLD_SECONDS = (300, 600, 1200, 2400, 3600)

# 진단에 시간당 요청 수를 남기려고 하루치 요청 시각을 둬요.
# A day of request times, for the calls-per-hour figures in diagnostics.
CALL_HISTORY_SECONDS = 24 * 3600

# 예전에 있던 기기가 기기 목록에서 0개로 나오면 목록을 다시 읽는 간격 (초).
# 5분, 15분 뒤, 그다음은 돌아올 때까지 매시간이에요. 목록이 정상이면 읽지 않아요.
# When a kind of device that worked before shows 0 in the device list, read the
# list again after these delays (seconds): 5 min, 15 min, then hourly until it
# returns. A normal list adds no reads.
LIST_RECHECK_SECONDS = (300, 900, 3600)

# 자주 읽기 옵션에 보여 줄 기기 이름 / Device names for the frequent-read option.
READ_LABELS = {
    "livinglight": ("조명", "Lights"),
    "thermostat": ("난방", "Heating"),
    "gas": ("가스", "Gas valve"),
    "doorlock": ("도어락", "Door lock"),
    "ventil": ("환기", "Ventilation"),
    "mode": ("외출 모드", "Away mode"),
    "smartlight": ("스마트 조명", "Smart light"),
    "aircon": ("에어컨", "Air conditioner"),
    "sysaircon": ("시스템 에어컨", "System air conditioner"),
    "curtain": ("커튼", "Curtain"),
    "blind": ("블라인드", "Blind"),
}


def clamp_frequent_minutes(value: Any) -> int:
    """자주 읽기 간격 (분) / The frequent-read interval in minutes."""
    try:
        minutes = int(float(value))
    except (TypeError, ValueError):
        return DEFAULT_FREQUENT_MINUTES
    return min(max(minutes, FREQUENT_MINUTES_RANGE[0]), FREQUENT_MINUTES_RANGE[1])


class ServerReplyError(Exception):
    """단지 서버의 HTTP 오류와 서버가 보낸 내용.
    An HTTP error from the complex server, with what the server said."""

    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


async def reply_json(response) -> Any:
    """응답을 JSON 으로 읽어요. HTTP 오류면 서버가 보낸 본문을 담아 알려요.
    Read a reply as JSON; on an HTTP error, raise with the server's body,
    since the status line alone (e.g. 500 Internal Server Error) says nothing."""
    if response.status >= 400:
        try:
            body = (await response.text(errors="replace")).strip()[:200]
        except Exception:  # noqa: BLE001
            body = ""
        raise ServerReplyError(
            f"HTTP {response.status} from the complex server"
            + (f": {body}" if body else ""),
            response.status,
        )
    return await response.json(content_type=None)


# 서버가 이만큼 계속 안 받아 주면 엔티티를 사용 불가로 하고 알림을 띄워요.
# After this long without a good reply, entities go unavailable and a
# notification goes up.
OUTAGE_GRACE_SECONDS = 300
OUTAGE_CHECK_SECONDS = 60


def server_down(ex: Exception) -> bool:
    """서버가 안 받아 준 실패 (시간 초과, 연결 실패, 401) 인지.
    A failure that says the server is down or refusing us (timeout, no
    connection, 401), not that a device is missing."""
    if isinstance(ex, ServerReplyError):
        return ex.status == 401
    return isinstance(
        ex, (asyncio.TimeoutError, TimeoutError, aiohttp.ClientConnectionError)
    )


def why(ex: Exception) -> str:
    """로그에 쓸 실패 이유 / A failure's reason for the log."""
    if isinstance(ex, ServerReplyError):
        return str(ex)
    if isinstance(ex, (asyncio.TimeoutError, TimeoutError)):
        return "no reply from the complex server (timeout)"
    text = str(ex)
    return f"{type(ex).__name__}: {text}" if text else type(ex).__name__


class CenterAPIv2:
    """Initialize CenterAPIv2 for Smart Home 2.0 API."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry
    ) -> None:
        """Initialize the CenterAPIv2."""
        # 기능 상태 조회가 result:fail 로 오면 공식 앱은 알림을 띄웁니다.
        # 우리는 백그라운드로 계속 조회하므로, 처음 실패할 때 한 번만
        # 오류를 남기고 복구되면 다시 알립니다 (이슈 #24 의 ventil·gas
        # 로그 소음).
        # A feature status read that comes back result:fail means the
        # cloud could not read the device; the official app alerts on it
        # too. We poll in the background, so log the error once per
        # failure and again on recovery, keyed by f"{feature}/{room}"
        # (the ventil/gas log noise in issue #24).
        self.feature_status_failed: set[str] = set()
        # 서버가 안 받아 주기 시작한 때 (monotonic) 와 이유. 오래가면 엔티티를
        # 사용 불가로 하고 알림을 띄워요 (_check_outage).
        # When the server stopped giving good replies (monotonic) and why; a
        # long outage makes entities unavailable with a notification.
        self.server_available = True
        self.outages = 0
        self._down_since: float | None = None
        self._down_reason = ""
        self._login_refused = ""
        # 서버가 거절해서 멈춘 동안 (monotonic 끝 시각), 연달아 거절한 수,
        # 다시 시작할 예약. / The pause after a refusal (monotonic end), the
        # refusals in a row, and the scheduled resume.
        self._hold_until = 0.0
        self._refusals = 0
        self._hold_unsub: Any = None
        self._refresh_session_fn: Any = None
        # 진단용 요청 시각 (POSIX 초), 하루치 / Request times for
        # diagnostics (POSIX seconds), one day.
        self.call_times: deque[float] = deque()
        # 자주 읽을 기기 (읽기 키) 와 간격. 온도조절기 밖의 것은 따로 차례를 둬요.
        # Devices to read often (read keys) and how often; those that aren't
        # thermostats keep their own schedule.
        options = entry.options or {}
        self.frequent_reads: set[str] = {
            str(key) for key in (options.get(CONF_FREQUENT_READS) or [])
        }
        # 읽지 않을 기기. 자주 읽기에 같이 골라도 읽지 않아요.
        # Devices never read; a pick here wins over frequent reads.
        self.skip_reads: set[str] = {
            str(key) for key in (options.get(CONF_SKIP_READS) or [])
        }
        self.frequent_reads -= self.skip_reads
        self.frequent_s: int = 60 * clamp_frequent_minutes(
            options.get(CONF_FREQUENT_MINUTES, DEFAULT_FREQUENT_MINUTES)
        )
        self.frequent_other: list[tuple[str, int, str | None]] = []
        self.frequent_next: dict[str, float] = {}
        self.frequent_running = False
        # 새로 읽기 버튼이 다시 되는 시각 / When the refresh button works again.
        self.refresh_next = 0.0
        # 기기 목록에서 나온 (온도조절기 밖의) 읽기 전부, 옵션과 추정에 써요.
        # Every read from the feature list other than thermostats, for the
        # option and the estimate.
        self.other_reads: list[tuple[str, int, str | None]] = []
        # 읽기에 실패하면 다음 조회(기본 30분)까지 기다리지 않고 1분 뒤 한 번
        # 더 읽어요. 실패한 것만, 한 번만 다시 읽어서 서버에 부담이 없어요.
        # 키 → 예약 취소 함수.
        # A failed read is retried once a minute later instead of waiting for
        # the next poll (30 min by default). Only failed reads, only once, so
        # the server sees almost no extra load. Key -> cancel callback.
        self.feature_status_retry: dict[str, Any] = {}
        # 한 번도 읽힌 적 없는 읽기가 READ_BACKOFF_THRESHOLD 번 연달아
        # 실패하면 한 시간에 한 번만 읽어요 (iPark 앱 방식과 같아요). 단지에
        # 없는 기기를 30분마다 계속 묻지 않으려고요. 키 → 다음 읽기 시각.
        # A read that has never worked and fails READ_BACKOFF_THRESHOLD times
        # in a row drops to once an hour (as on the iPark app route), so a
        # device the complex doesn't have isn't asked about every 30 min.
        # Key -> monotonic time of the next try.
        self.read_ever_ok: set[str] = set()
        self.read_fail_streak: dict[str, int] = {}
        self.read_next_try: dict[str, float] = {}
        # 온도조절기 읽기는 30분 조회에서 빠지고 방마다 차례를 따로 가져요.
        # Thermostat reads leave the 30 min pass and keep their own schedule
        # per room. Read key -> monotonic due time.
        self.thermostat_reads: list[tuple[str, int, str | None]] = []
        self.thermostat_next: dict[str, float] = {}
        self.thermostat_running: bool = False
        # 설정 범위 밖이라 방이 아닌 줄 (예: "6"). / Rows that are not rooms.
        self.thermostat_ignored: set[str] = set()
        # 방마다 고른 온도계 (방 번호 → entity_id). 온도조절기 기기 페이지의
        # 선택 엔티티가 옵션에 저장해요.
        # Each room's thermometer (room -> entity_id), saved in the options by
        # the select entity on the thermostat device page.
        self.room_sensors: dict[int, str] = {
            room: entity_id
            for room in ROOM_PROBE_RANGE
            if (entity_id := (entry.options or {}).get(room_temp_sensor_key(room)))
        }
        # 방마다 센서 구독 해제 함수 / Each room's sensor unsubscribe.
        self._room_sensor_unsub: dict[int, Any] = {}
        self._seeded_rooms: set[int] = set()
        # 방별 온도조절기(2.0 "division")의 슬로우 듀티 사이클이에요. iPark 앱
        # 방식과 같은 제어기라, 프리셋을 고르면 그 방을 분 단위로 켰다 껐다 해요.
        # The slow duty cycle for per-room thermostats (2.0 "division"). The
        # same controller as the iPark app route: picking a preset cycles
        # that room on and off over minutes.
        self.duty_cycle = DutyCycleController(
            send_command=self._send_duty_pulse,
            on_state_change=self._duty_cycle_changed,
            pulse_order=(entry.options or {}).get(CONF_DUTY_PULSE_ORDER),
            room_pulse_min=room_valve_open_minutes((entry.options or {})),
            night_setback=night_setback_from_options((entry.options or {})),
            slab_upkeep=slab_upkeep_from_options((entry.options or {})),
            room_night_pulses=room_night_pulses((entry.options or {})),
            boost_minutes=(entry.options or {}).get(CONF_BOOST_MINUTES),
            min_rest_minutes=(entry.options or {}).get(CONF_DUTY_MIN_REST),
            refresh=self._read_room_now,
            link_up=lambda: self.server_available and not self.holding(),
        )
        # 예전 설정에서 월패드 IP 를 넣었으면 엘리베이터 호출을 켰다는 뜻이에요.
        # An old setup with a wallpad IP opted in to elevator calls.
        self.register_elevator: str | None = entry.data.get(CONF_IP_ADDRESS)
        # 단지가 쓰는 부가 기능. 아직 못 읽었으면 None 이에요 (다음 조회 때
        # 다시 읽어요). Extra features the complex offers; None until read
        # (retried on the next poll).
        self.site_categories: set[str] | None = None
        # refs/site 의 site_energy (에너지 종류 수) / energy kinds the complex has.
        self.site_energy: int = 0
        # 하루 단위 전기를 한 번 다 채웠나 / Daily electricity filled in once.
        self.daily_energy_filled = False
        # 공동현관 문 id → 로비폰 표시 이름. / Lobby door id -> lobby phone name.
        self.lobby_doors: dict[str, str] = {}
        # 공동현관 목록을 읽었는지 / Whether the lobby door list has been read.
        self.lobby_doors_read = False
        # 연속으로 실패한 토큰 갱신 수 / Token refreshes failed in a row.
        self.session_refresh_failures = 0
        # 도어락 unit 이름과 마지막 상태 / Door lock unit names and last states
        self.doorlock_units: dict[int, str] = {}
        self.doorlock_states: dict[int, str] = {}
        # 외출방범 / away mode: unit 이름과 마지막 상태 ("normal", "unoccupied" ...).
        self.mode_units: dict[int, str] = {}
        # 난방 설정 온도 단위. 앱은 기능의 option 을 쓰고 없으면 0.5 지만,
        # 방별 단지 한 곳의 서버는 23.5 에 result:fail 이라 option 이 없으면 1도로 해요.
        # Thermostat setpoint step. The app uses the feature's "option" and
        # falls back to 0.5, but one per-room complex's server answers 23.5 with
        # result:fail, so without an option we use whole degrees.
        self.thermostat_step: float | None = None
        self.mode_states: dict[int, str] = {}
        # 방마다 따로 읽는 온도조절기의 방 수 (기능 목록의 "division").
        # 0 이면 예전 방식이에요. Rooms of a per-room thermostat (the
        # feature list's "division"); 0 means the older layout.
        self.thermostat_division: int = 0
        # 방별 환기 unit 이름 (상태 조회 응답 그대로). 공식 앱은 이 이름을
        # 그대로 돌려보냅니다. 아직 모르면 "ventil" (앱의 기본값과 같음).
        # Ventilation unit name per room, as the status reply gives it. The
        # official app sends this name back unchanged; until it is known we
        # use "ventil", which is also the app's own fallback.
        self.ventil_units: dict[int, str] = {}

        # 차량 입출차: 옵션 값과 마지막으로 본 기록 id (HA 저장소에 남겨서
        # 다시 시작해도 같은 기록을 두 번 내지 않아요).
        # Car entries: the option and the newest record id seen, kept in HA
        # storage so a restart never fires the same record twice.
        car_poll = (entry.options or {}).get(CONF_CAR_POLL, DEFAULT_CAR_POLL)
        self.car_poll: str = car_poll if car_poll in CAR_POLL_MODES else DEFAULT_CAR_POLL
        # 에너지 읽기 방식과, 하루 한 번일 때 전날 읽은 값과 비교할 행.
        # The energy-read mode and, when once a day, the last row seen (to
        # tell whether the server has posted since) and the retries left.
        energy_reads = (entry.options or {}).get(CONF_ENERGY_READS, DEFAULT_ENERGY_READS)
        self.energy_reads: str = (
            energy_reads if energy_reads in ENERGY_READS_MODES else DEFAULT_ENERGY_READS
        )
        self._energy_row_seen: str | None = None
        self._energy_pending = False
        self._energy_tries = 0
        # 엔티티를 모두 꺼서 읽지 않는 읽기 키 (로그를 한 번만 남기려고).
        # Read keys skipped because all their entities are disabled (logged once).
        self.reads_disabled: set[str] = set()
        self.car_last_id: int | None = None
        self.car_reading = False
        # 아직 이벤트로 내지 않은 기록 (엔티티가 꺼내 가요). 저장소에는 마지막
        # id 만 둬요. / Records not yet fired; the entity takes them. Storage
        # keeps only the last id.
        self.car_queue: deque[dict] = deque(maxlen=50)
        self.car_loaded = False
        self.car_unknown_modes: set = set()
        self.car_store = None

        self.features_list: list[dict] = []
        self._list_recheck_unsub = None
        self._list_rechecks = 0
        # 진단용 최근 서버 요청 (방식, 경로, 상태, 실패 시 응답 앞부분).
        # 예전에는 실패해도 상태 줄만 로그에 남아서 서버가 왜 거절했는지
        # 알 수 없었습니다 (이슈 #8).
        # Recent server requests for diagnostics (method, path, status and,
        # on failure, the start of the reply). Failures used to log only the
        # status line, so we couldn't see why the server refused (issue #8).
        self.request_events: deque[dict] = deque(maxlen=50)
        # 1.0 장치별 마지막 응답 (iPark 앱 표와 같은 모양). 1.0 서버는 실패도
        # HTTP 200 으로 답해서 요청 기록만으로는 어느 장치가 안 되는지 몰라요.
        # 1.0's last reply per device, shaped like the iPark app's table. The
        # 1.0 server answers failures with HTTP 200 too, so the request record
        # alone can't tell which device isn't working.
        self.v1_status: dict[str, dict[str, Any]] = {}
        self.v1_bad_reply: dict[str, str] = {}

    def _trace_config(self) -> aiohttp.TraceConfig:
        """요청 기록용 aiohttp 추적 / aiohttp tracing that records requests."""
        trace = aiohttp.TraceConfig()
        trace.on_request_end.append(self._on_request_end)
        trace.on_request_exception.append(self._on_request_exception)
        return trace

    def _note_request(self, method: str, url, **fields: Any) -> None:
        # 쿼리는 unit 만 남겨요 (v1 로그인은 아이디와 비밀번호를 쿼리로 보냄).
        # unit 은 방별 온도조절기 읽기를 구분해 줘요.
        # Only the unit query is kept: the v1 login sends the username and
        # password in the query. unit tells the per-room thermostat reads apart.
        # 1.0 은 장치를 req_name 과 번호로 고르므로 그것도 남겨요.
        # 1.0 picks the device by req_name and number, so those stay too.
        path = url.path
        kept = "&".join(
            f"{key}={url.query[key]}"
            for key in ("unit", "req_name", "req_dev_num", "req_unit_num")
            if url.query.get(key)
        )
        if kept:
            path += f"?{kept}"
        self._count_call()
        self.request_events.append({
            "time": datetime.now().isoformat(timespec="seconds"),
            "method": method,
            "host": url.host,
            "path": path,
            **fields,
        })

    async def _on_request_end(self, session, ctx, params) -> None:
        response = params.response
        body = None
        if response.status >= 400:
            try:
                # 오류 응답만 읽어요. aiohttp 가 본문을 보관하므로 호출한 쪽도
                # 그대로 읽을 수 있어요. Only error replies are read; aiohttp
                # keeps the body, so the caller can still read it.
                body = (await response.text(errors="replace"))[:200]
            except Exception as ex:  # noqa: BLE001
                body = f"<unreadable: {type(ex).__name__}>"
        self._note_request(params.method, params.url, status=response.status, body=body)
        if response.status in REFUSAL_STATUSES:
            self._refused(response.status)

    async def _on_request_exception(self, session, ctx, params) -> None:
        self._note_request(
            params.method, params.url,
            error=f"{type(params.exception).__name__}: {params.exception}"[:200],
        )

    async def _v2_device_status(self, args=None):
        """Update device status for v2 API."""
        if self.holding():
            LOGGER.debug("Skipping the device update: paused after a refusal")
            return
        if isinstance(args, datetime):
            self.last_update_time = datetime.now()
        
        if self.features_list:
            await self.process_features(self.features_list)
        else:
            await self.fetch_feature_list()
        
        if self._site_read_pending():
            await self.fetch_site_features()
            # 처음 한 번만 여기서 읽고, 그다음은 매시 10분에 읽어요.
            # Read here once at first; after that, at 10 past each hour.
            if self.site_energy and self._energy_wanted():
                await self.fetch_v2_energy()
        elif self._lobby_read_pending():
            await self.fetch_lobby_doors()

        # 2분마다 읽는 설정이면 첫 읽기만 여기서 해요.
        # With 2-minute reads, only the first read happens here.
        if self.car_poll != CAR_POLL_FAST or not self.car_loaded:
            await self.fetch_cars()

        if not self.features_list or self._site_read_pending() or self._lobby_read_pending():
            # 기기 목록이나 단지 기능을 못 읽었으면 1분 뒤 한 번 더 해요.
            # Feature list or site features unread: try once more in a minute.
            self._retry_v2_device_status()

        self._register_elevator_buttons()

    def _retry_v2_device_status(self) -> None:
        """기기 목록 읽기를 1분 뒤 한 번 다시 해요 / Retry the feature list once."""
        key = "device_status"
        if key in self.feature_status_retry:
            return

        async def _reread() -> None:
            # 못 읽은 것만 다시 읽어요. / Re-read only what failed.
            if not self.features_list:
                await self.fetch_feature_list()
            if self._site_read_pending():
                await self.fetch_site_features()
                if self.site_energy:
                    await self.fetch_v2_energy()
                self._register_elevator_buttons()
            elif self._lobby_read_pending():
                await self.fetch_lobby_doors()

        @callback
        def _retry(_now) -> None:
            self.feature_status_retry.pop(key, None)
            self.hass.async_create_task(_reread())

        self.feature_status_retry[key] = async_call_later(
            self.hass, FEATURE_STATUS_RETRY_SECONDS, _retry
        )

    def _register_elevator_buttons(self) -> None:
        """하향·상향 호출 버튼을 만들어요 / Register the down and up call buttons.

        앱처럼 호출만 있어요. 층수·방향은 관리자용 스트림에만 있었는데 2.0
        계정으로도 401 이라 v1.4.36 이후 뺐어요. 호출은 엘리베이터와 상관없이
        같은 요청이라 하향 버튼은 하나예요.
        Calls only, like the app. Floor and direction came only from the
        admin stream, which answers 401 even to a 2.0 account, so they were
        removed after v1.4.36. Every car's call is the same request, so
        there is one down button.
        """
        if self.register_elevator or self.elevator_supported:
            self.set_device("elevator", 1, "1", False)
            self.set_device("elevator", 1, "up", False)

    @property
    def elevator_supported(self) -> bool:
        """단지가 엘리베이터 호출을 지원하는지 / Whether the complex offers calls."""
        return bool(self.site_categories and "elevator" in self.site_categories)

    def _v2_headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "User-Agent": V2_USER_AGENT,
            "access-token": self.entry.data[CONF_SESSION]["access-token"],
        }

    async def fetch_site_features(self) -> None:
        """단지 부가 기능과 공동현관 목록을 읽어요 / Read extra features and lobby doors.

        공식 앱 홈 화면과 같아요: refs/site 의 additional 에 "elevator" 가
        있으면 엘리베이터 호출, "onepass" 가 있으면 공동현관 문열기를 보여줘요.
        Same as the official app's home screen: "elevator" in refs/site
        additional shows elevator calls, "onepass" shows the lobby doors.
        """
        base = self.entry.data[CONF_SESSION][CONF_URL]
        try:
            async with self.session.get(
                f"{base}{V2_SITE_PATH}", headers=self._v2_headers()
            ) as response:
                site = await reply_json(response)
            additional = site.get("additional") or []
            if isinstance(additional, str):
                additional = json.loads(additional or "[]")
            categories = {
                a["category"] for a in additional
                if isinstance(a, dict) and a.get("category")
            }
            try:
                energy_kinds = int(site.get("site_energy") or 0)
            except (TypeError, ValueError):
                energy_kinds = 0
        except Exception as ex:
            self._note_site_read("site", "Could not read the complex's features", ex)
            return
        self._note_site_read("site", "Complex features")
        LOGGER.debug(f"Complex features: {sorted(categories)}")
        # 공동현관을 못 읽어도 엘리베이터와 에너지는 나와야 해요.
        # Elevator and energy must not wait on the lobby door list.
        self.site_energy = max(0, min(energy_kinds, len(V2_ENERGY_KINDS)))
        self.site_categories = categories
        if "onepass" in categories:
            await self.fetch_lobby_doors()

    def _site_read_pending(self) -> bool:
        """단지 기능을 아직 못 읽었고 백오프 중이 아니면 참.
        True while the complex features are unread and not backed off."""
        return self.site_categories is None and self.read_due("site")

    def _lobby_read_pending(self) -> bool:
        """공동현관이 있는데 목록을 아직 못 읽었으면 참.
        True while the complex has lobby doors whose list is unread."""
        return (
            bool(self.site_categories and "onepass" in self.site_categories)
            and not self.lobby_doors_read
            and self.read_due("lobby_doors")
        )

    def _note_site_read(self, key: str, what: str, ex: Exception | None = None) -> None:
        """단지 기능·공동현관 읽기 결과를 남겨요 (복구될 때까지 한 번만 경고).
        Log a site or lobby read: one warning until it recovers, then debug."""
        self._note_read_result(key, what, ex is None)
        if ex is None:
            if key in self.feature_status_failed:
                self.feature_status_failed.discard(key)
                LOGGER.info(f"{what}: read recovered")
            return
        msg = f"{what}: {why(ex)}"
        if key in self.feature_status_failed:
            LOGGER.debug(msg)
        else:
            self.feature_status_failed.add(key)
            LOGGER.warning(msg)

    def _note_failure_once(
        self, key: str, msg: str, log: Callable = LOGGER.warning
    ) -> None:
        """복구될 때까지 한 번만 남겨요 (백오프 없이) / Log once until it
        recovers, without the never-answered backoff (for timed reads)."""
        if key in self.feature_status_failed:
            LOGGER.debug(msg)
        else:
            self.feature_status_failed.add(key)
            log(msg)

    def _note_recovered_once(self, key: str, what: str) -> None:
        if key in self.feature_status_failed:
            self.feature_status_failed.discard(key)
            LOGGER.info(f"{what}: read recovered")

    async def fetch_lobby_doors(self) -> None:
        """공동현관 목록을 읽어요 / Read the lobby door list."""
        base = self.entry.data[CONF_SESSION][CONF_URL]
        try:
            async with self.session.get(
                f"{base}{V2_LOBBY_DOORS_PATH}", headers=self._v2_headers()
            ) as response:
                doors = await reply_json(response)
        except Exception as ex:
            self._note_site_read("lobby_doors", "Could not read the lobby doors", ex)
            return
        self._note_site_read("lobby_doors", "Lobby doors")
        self.lobby_doors_read = True
        parsed = []
        for door in doors if isinstance(doors, list) else []:
            if not isinstance(door, dict) or door.get("id") is None:
                continue
            try:
                parsed.append((int(door.get("lobby_id") or 0), int(door["id"]), door))
            except (TypeError, ValueError):
                LOGGER.debug(f"Skipping a lobby door with an odd id: {door}")
        # 앱처럼 lobby_id 순서예요. / Ordered by lobby_id, as in the app.
        for _order, door_num, door in sorted(parsed, key=lambda p: p[0]):
            door_id = str(door["id"])
            self.lobby_doors[door_id] = door.get("lobby_name") or door_id
            self.set_device("lobby", door_num, None, False)

    async def fetch_v2_energy(self) -> None:
        """이번 달 에너지 사용량을 읽어요 / Read this month's energy usage.

        공식 앱의 에너지 화면과 같은 값이에요. 종류마다 우리 집 사용량과
        같은 평형 평균 (앱의 "동일평균", PYE_AVG), 센서 두 개예요 (iPark 앱
        방식과 같은 이름). 전기 말고는 단지 평균 (ALL_AVG) 이에요. 이번 달 행이
        아직 없으면 (월초) 0 이에요. 지난달 값을 이번 달처럼
        보여 주지 않으려고요. 실패하면 1분 뒤 한 번 더 읽어요.

        The same figures as the official app's energy screen: per kind, this
        home's usage and the average of same-size homes (the app's
        "동일평균", PYE_AVG), two sensors (named as on the iPark app route).
        All but electricity use the complex average (ALL_AVG) instead. When this month's row isn't there yet (start of the
        month) the sensors show 0, so last month's total never shows as this
        month's. A failed read is retried once a minute later.
        """
        ok = await self._fetch_v2_energy()
        if ok:
            await self._fetch_v2_daily_energy()
            return
        key = "energy"
        if key in self.feature_status_retry:
            return

        @callback
        def _retry(_now) -> None:
            self.feature_status_retry.pop(key, None)
            self.hass.async_create_task(self._fetch_v2_energy())

        self.feature_status_retry[key] = async_call_later(
            self.hass, FEATURE_STATUS_RETRY_SECONDS, _retry
        )

    async def _fetch_v2_energy(self) -> bool:
        base = self.entry.data[CONF_SESSION][CONF_URL]
        try:
            async with self.session.get(
                f"{base}{V2_ENERGY_PATH}", headers=self._v2_headers()
            ) as response:
                rows = await reply_json(response)
        except Exception as ex:
            self._note_failure_once("energy", f"Could not read energy usage: {why(ex)}")
            return False
        row = rows[0] if isinstance(rows, list) and rows else rows
        if not isinstance(row, dict):
            self._note_failure_once("energy", f"Unexpected energy reply: {str(rows)[:200]}")
            return False
        return self._apply_energy_row(row)

    def _apply_energy_row(self, row: dict) -> bool:
        """한 달 행을 센서로 / One month's row into the sensors (3.0 too)."""
        self._note_recovered_once("energy", "Energy usage")
        self._energy_row_seen = json.dumps(row, sort_keys=True, default=str)
        now = datetime.now()
        try:
            same_month = (
                int(row.get("ENERGY_YEAR")) == now.year
                and int(row.get("ENERGY_MONTH")) == now.month
            )
        except (TypeError, ValueError):
            same_month = False
        if not same_month:
            # 월초라 이번 달 행이 아직 없어요. 지난달 합계를 이번 달처럼 보여
            # 주지 않게 0 으로 둬요. / Start of the month, no row yet: show 0
            # so last month's total doesn't pass for this month's.
            LOGGER.debug(
                "No energy row for this month yet: %s-%s",
                row.get("ENERGY_YEAR"), row.get("ENERGY_MONTH"),
            )
            for kind in V2_ENERGY_KINDS[: self.site_energy]:
                for scope in ("mine", "avg"):
                    self.set_device("energy", 1, f"{scope}_{kind}", 0.0)
            return True
        for n, kind in enumerate(V2_ENERGY_KINDS[: self.site_energy], start=1):
            # 같은 평형 평균은 정수로만 와서 전기만 써요. 나머지는 소수가 있는
            # 단지 평균이에요. / The same-size average comes as whole numbers,
            # so only electricity uses it; the rest use the complex average,
            # which has decimals.
            avg = "ALL_AVG" if kind in V2_ENERGY_COMPLEX_AVG_KINDS else "PYE_AVG"
            for scope, field in (("mine", "ENERGY_USE"), ("avg", avg)):
                value = row.get(f"{field}{n:02d}")
                if isinstance(value, (int, float)):
                    self.set_device("energy", 1, f"{scope}_{kind}", float(value))
        return True

    async def _fetch_v2_daily_energy(self) -> None:
        """오늘 전기와 하루 단위 통계 / Today's electricity and the daily
        statistics. Not retried: the next hourly read catches up."""
        limit = V2_ENERGY_DAILY_RECENT if self.daily_energy_filled else V2_ENERGY_DAILY_BACKFILL
        base = self.entry.data[CONF_SESSION][CONF_URL]
        try:
            async with self.session.get(
                f"{base}{V2_ENERGY_DAILY_PATH.format(limit=limit)}",
                headers=self._v2_headers(),
            ) as response:
                rows = await reply_json(response)
        except Exception as ex:
            LOGGER.debug("Could not read daily energy: %s", why(ex))
            return
        await self._apply_daily_energy(daily_electricity(rows))

    async def _apply_daily_energy(self, days: dict) -> None:
        """날짜별 전기를 센서와 통계로 / Daily electricity into the sensor
        and the statistics (3.0 too)."""
        # 자정 직후엔 오늘 행이 아직 없어요. / Just after midnight there is
        # no row for today yet.
        self.set_device("energy", 1, "today_elec", days.get(date.today(), 0.0))
        try:
            await async_import_electricity(self.hass, days)
        except Exception as ex:  # noqa: BLE001
            LOGGER.warning("Could not save daily electricity statistics: %s", ex)
            return
        self.daily_energy_filled = True

    def _car_unique_id(self) -> str:
        """차량 이벤트 엔티티의 unique_id (initial_device 와 같은 규칙).
        The car event entity's unique_id, by the same rule as initial_device."""
        return f"{BRAND_PREFIX}_car_1-{self.get_short_hash(self.hub_id)}"

    def _car_reads_wanted(self) -> bool:
        """옵션이 끄기가 아니고 엔티티를 비활성화하지 않았으면 참.
        True unless the option is off or the entity is disabled in HA."""
        return self.car_poll != CAR_POLL_OFF and not self._car_entity_disabled()

    def _car_entity_disabled(self) -> bool:
        """차량 엔티티를 HA 에서 껐나 / Is the car entity disabled in HA?"""
        registry = er.async_get(self.hass)
        entity_id = registry.async_get_entity_id("event", DOMAIN, self._car_unique_id())
        entry = registry.async_get(entity_id) if entity_id else None
        return bool(entry and entry.disabled)

    async def read_cars_fast(self, _now=None) -> None:
        """2분 타이머 / The 2-minute timer."""
        if not self.holding():
            await self.fetch_cars()

    async def fetch_cars(self) -> None:
        """차량 입출차 기록을 읽어요 / Read the car entry records.

        공식 앱의 입출차 조회와 같은 목록이에요. 새 기록마다 이벤트를 하나씩,
        오래된 것부터 내요. 차량 번호는 이벤트에만 담고 로그에는 남기지 않아요.
        목록을 못 읽으면 (기능이 없는 단지) 다른 읽기와 같이 백오프해요.
        The same list as the official app's car history. Each new record
        fires one event, oldest first. The plate goes only into the event,
        never into the log. A complex without the feature backs off like
        any other failed read.
        """
        key = "cars"
        if self.car_reading or not self._car_reads_wanted() or not self.read_due(key):
            return
        self.car_reading = True
        try:
            await self._fetch_cars(key)
        finally:
            self.car_reading = False

    async def _fetch_cars(self, key: str) -> None:
        base = self.entry.data[CONF_SESSION][CONF_URL]
        limit = CAR_FAST_LIMIT if self.car_poll == CAR_POLL_FAST else CAR_REGULAR_LIMIT
        try:
            async with self.session.get(
                f"{base}{V2_CARS_PATH}?skip=0&limit={limit}", headers=self._v2_headers()
            ) as response:
                rows = await reply_json(response)
            # 기록이 하나면 목록 대신 객체 하나로 올 수 있어요 (공식 앱도 감싸요).
            # One record can come as a single object, not a list; the official
            # app wraps it too.
            if isinstance(rows, dict) and "id" in rows:
                rows = [rows]
            if not isinstance(rows, list):
                raise ValueError(f"not a list ({type(rows).__name__})")
        except Exception as ex:
            self._note_site_read(key, "Could not read the car entries", ex)
            return
        self._note_site_read(key, "Car entries")
        records = []
        for row in rows:
            try:
                records.append((int(row["id"]), row))
            except (TypeError, ValueError, KeyError):
                LOGGER.debug("Skipping a car record without an id")
        records.sort(key=lambda r: r[0])
        if not self.car_loaded:
            self.car_last_id = await self._car_load_last_id()
            self.car_loaded = True
        # 처음이면 목록 전체를, 그다음에는 마지막으로 본 것보다 새 기록만 내요.
        # HA 가 꺼져 있던 동안의 기록도 다시 켜면 채워져요.
        # The first time, the whole list; after that, only records newer than
        # the last one seen, so entries made while HA was off are filled in.
        # 엔티티는 가장 최근 기록으로 만들어요. 새 기록이 없어도 다시 시작한
        # 뒤 엔티티가 생겨야 하니까요. 이벤트는 새 기록만 내요.
        # The entity is backed by the newest record, so it exists after a
        # restart even with nothing new; only new records fire events.
        shown = None
        for rid, row in records:
            new = self.car_last_id is None or rid > self.car_last_id
            record = self._car_record(rid, row)
            if record is None:
                # 다른 단지가 앱 표에 없는 값을 쓰면 알 수 있게 한 번 남겨요.
                # Logged once per value, so a complex using a value missing
                # from the app's table shows up in a report.
                mode = row.get("car_mode")
                if new and mode not in self.car_unknown_modes:
                    self.car_unknown_modes.add(mode)
                    LOGGER.warning(
                        f"Car record {rid} skipped: unknown car_mode {mode!r} "
                        f"(known: {', '.join(V2_CAR_EVENTS)})"
                    )
                continue
            shown = record
            if new:
                LOGGER.debug(f"Car record {rid}: {record['event']}")
                self.car_queue.append(record)
        newest = records[-1][0] if records else 0
        if self.car_last_id is None or newest > self.car_last_id:
            self.car_last_id = newest
            self._car_save_last_id(newest)
        if shown:
            self.set_device("car", 1, None, shown)

    def _car_storage(self):
        if self.car_store is None:
            from homeassistant.helpers.storage import Store

            self.car_store = Store(self.hass, 1, f"{DOMAIN}.cars.{self.entry.entry_id}")
        return self.car_store

    async def _car_load_last_id(self) -> int | None:
        """저장한 마지막 기록 id / The last record id saved, None the first time."""
        try:
            data = await self._car_storage().async_load()
        except Exception as ex:  # noqa: BLE001
            LOGGER.warning(
                f"Could not load the saved car record id, so recent car entries "
                f"may show again: {why(ex)}"
            )
            return None
        value = data.get("last_id") if isinstance(data, dict) else None
        return value if isinstance(value, int) else None

    def _car_save_last_id(self, last_id: int) -> None:
        self._car_storage().async_delay_save(lambda: {"last_id": last_id}, 5)

    @staticmethod
    def _car_record(rid: int, row: dict) -> dict | None:
        """기록 한 줄을 이벤트 내용으로 / One record as event data (None if unknown)."""
        event = V2_CAR_EVENTS.get(str(row.get("car_mode")))
        if event is None:
            return None
        return {
            "id": rid,
            "event": event,
            "plate": row.get("car_num"),
            "location": row.get("park_loca"),
            "time": row.get("created_at"),
        }

    async def open_lobby_door(self, door_id: int) -> None:
        """공동현관 문을 열어요 / Open a lobby door, as the app does."""
        base = self.entry.data[CONF_SESSION][CONF_URL]
        alias = self.entry.data[CONF_SESSION].get("alias") or V2_DEVICE_ALIAS
        name = self.lobby_doors.get(str(door_id), door_id)
        try:
            async with self.session.post(
                f"{base}{V2_LOBBY_DOORS_PATH}/{door_id}/apply",
                headers=self._v2_headers(),
                json={"appname": V2_LOBBY_APP_NAME, "alias": alias},
            ) as response:
                resp = await reply_json(response)
        except Exception as ex:
            # 앱: "로비폰으로부터 응답이 없습니다." / The app: no reply from the lobby phone.
            LOGGER.error(f"Lobby door {name}: no reply from the lobby phone ({why(ex)})")
            return
        if isinstance(resp, dict) and resp.get("result") == "fail":
            LOGGER.error(f"Lobby door {name}: the server could not open it: {resp}")
        else:
            LOGGER.info(f"Lobby door {name} opened")
    
    async def lock_doorlock(self, room_id: int) -> None:
        """도어락을 잠가요 / Lock the door lock, as the app does.

        공식 앱은 열려 있을 때만 {"unit": "1", "state": "close"} 를 보내고,
        2.5초 간격으로 5번까지 보내요. 잠겨 있으면 "닫기 기능만 제공" 알림만
        띄워요. 여기서는 잠긴 게 확인되면 멈춰요.
        The official app sends {"unit": "1", "state": "close"} only while the
        lock is open, up to 5 times 2.5 s apart. When it's already locked it
        only shows the "closing only" alert. Here we stop once it reads locked.
        """
        url = (
            f"{self.entry.data[CONF_SESSION][CONF_URL]}"
            f"/v2/api/features/doorlock/{room_id}/apply"
        )
        await self.fetch_feature_status("doorlock", room_id)
        state = self.doorlock_states.get(room_id)
        if state != "open":
            LOGGER.info(f"Door lock not locked again: it reads {state!r}, not open")
            return
        data = {"unit": self.doorlock_units.get(room_id, "1"), "state": "close"}
        for _ in range(5):
            try:
                async with self.session.put(
                    url=url, headers=self._v2_headers(), json=data
                ) as response:
                    resp = await reply_json(response)
                LOGGER.debug(f"Door lock close sent: {resp}")
            except Exception as ex:
                LOGGER.error(f"Error locking the door lock: {why(ex)}")
            await asyncio.sleep(2.5)
            await self.fetch_feature_status("doorlock", room_id)
            if self.doorlock_states.get(room_id) != "open":
                LOGGER.info("Door lock locked")
                return
        LOGGER.warning("Door lock still reads open after 5 lock commands")

    async def set_away_mode(self, room_id: int) -> None:
        """외출방범을 켜요 / Turn on away mode, as the app does.

        공식 앱은 "normal" (방범해제) 일 때만 {"unit": unit, "state":
        "unoccupied"} 를 보내요. 이미 켜져 있으면 알림만 띄워요. 끄기는
        월패드에서 해요.
        The official app sends {"unit": unit, "state": "unoccupied"} only
        while the state is "normal" (off); when it's already set it only
        shows an alert. Clearing it is done at the wallpad.
        """
        await self.fetch_feature_status("mode", room_id)
        state = self.mode_states.get(room_id)
        if state != "normal":
            LOGGER.info(f"Away mode not set: it reads {state!r}, not normal")
            return
        url = (
            f"{self.entry.data[CONF_SESSION][CONF_URL]}"
            f"/v2/api/features/mode/{room_id}/apply"
        )
        data = {"unit": self.mode_units.get(room_id, "null"), "state": "unoccupied"}
        try:
            async with self.session.put(
                url=url, headers=self._v2_headers(), json=data
            ) as response:
                resp = await reply_json(response)
            LOGGER.debug(f"Away mode set sent: {resp}")
        except Exception as ex:
            LOGGER.error(f"Error setting away mode: {why(ex)}")
            return
        await asyncio.sleep(2.5)
        await self.fetch_feature_status("mode", room_id)
        if self.mode_states.get(room_id) == "normal":
            LOGGER.warning(f"Away mode still reads normal after the command: {resp}")
        else:
            LOGGER.info("Away mode set")

    async def _v2_account_refresh_session(self, args=None) -> None:
        """아이디/비밀번호로 토큰을 새로 받아요 / Renew the token with ID and password."""
        data = self.entry.data
        try:
            resp, error = await v2_account_login(
                self.session,
                data[CONF_V2_ACCOUNT_URL],
                data[CONF_V2_ACCOUNT_ID],
                data[CONF_V2_ACCOUNT_PASSWORD],
            )
        except Exception as ex:
            self._session_refresh_failed(why(ex))
            return
        if error:
            self._session_refresh_failed(str(error[1]))
            return
        if self.session_refresh_failures:
            LOGGER.info("Session refresh recovered (ID/password login)")
            # 토큰이 끊겼을 수 있으니 바로 다 읽어요 / The token may have
            # lapsed; read everything now instead of at the next poll.
            self.hass.create_task(self._v2_device_status())
        self.session_refresh_failures = 0
        self._login_refused = ""
        LOGGER.debug("Session refreshed (ID/password login)")
        if isinstance(args, datetime):
            self.last_sess_refresh = datetime.now()
        self.hass.config_entries.async_update_entry(
            entry=self.entry, data={**data, CONF_SESSION: resp},
        )

    def _session_refresh_failed(self, reason: str) -> None:
        """토큰 갱신이 실패하면 곧 다시 해요 / Retry a failed token refresh soon.

        토큰은 60분짜리라 다음 50분 갱신까지 기다리면 40분쯤 로그아웃 상태예요.
        1분 뒤, 그다음은 5분마다 다시 해요. 오류는 복구될 때까지 한 번만 남겨요.
        The token lasts 60 min, so waiting for the next 50 min refresh would
        leave us logged out for about 40 min. Retry in 1 min, then every
        5 min; one error until it recovers.
        """
        self.session_refresh_failures += 1
        if not self._login_refused:
            self._login_refused = (
                f"the login has been refused since {datetime.now():%H:%M} "
                f"({reason}). If the official app can't log in either, the "
                "server is having trouble"
            )
        delay = (
            FEATURE_STATUS_RETRY_SECONDS if self.session_refresh_failures == 1
            else SESSION_REFRESH_RETRY_SECONDS
        )
        (LOGGER.error if self.session_refresh_failures == 1 else LOGGER.debug)(
            f"Session refresh failed, retrying in {delay} s: {reason}"
        )
        key = "session"
        if key in self.feature_status_retry:
            return

        @callback
        def _retry(_now) -> None:
            self.feature_status_retry.pop(key, None)
            if self.holding():
                return  # 멈춘 뒤 다시 받아요 / renewed when the pause ends
            self.hass.async_create_task(self._v2_account_refresh_session())

        self.feature_status_retry[key] = async_call_later(self.hass, delay, _retry)

    async def _v2_refresh_session(self, args=None):
        """Refresh session for v2 API."""
        if CONF_V2_ACCOUNT_ID in self.entry.data:
            await self._v2_account_refresh_session(args)
            return
        url = V2_LOGIN_URL
        # 공식 앱처럼 X-API-KEY 와 본문 "V2" 를 보내요 (#11, #12).
        # Send X-API-KEY and the "V2" body like the official app (#11, #12).
        headers = {
            "Content-Type": "application/json",
            "Authorization": self.entry.data[CONF_UUID],
            "X-API-KEY": V2_API_KEY,
            "User-Agent": V2_USER_AGENT
        }

        try:
            async with self.session.post(
                url=url, headers=headers, data=V2_LOGIN_BODY, timeout=5
            ) as response:
                resp = await response.json(content_type=None)

                if response.status != 200:
                    LOGGER.error(f"Login failed: {response.status} {resp}")
                    return
                if "err" in resp:
                    LOGGER.error(f"Session refresh failed: {resp['err']}")
                    return

                LOGGER.debug(f"Session refreshed: {resp}")
                if isinstance(args, datetime):
                    self.last_sess_refresh = datetime.now()
                self.hass.config_entries.async_update_entry(
                    entry=self.entry,
                    data={**self.entry.data, CONF_SESSION: resp},
                )
                await asyncio.sleep(1)
        except Exception as ex:
            LOGGER.error(f"Exception during session refresh: {why(ex)}")

    async def elevator_call_request(self, direction: str = "down"):
        """Send elevator call request ("down" or "up").

        공식 앱(아이파크 스마트홈2.0, com.mobiletalk.valley 1.5.4)처럼
        /v2/api/elevator/{down|up} 을 access-token 만으로 불러요. 예전에 쓰던
        관리자 경로 /v2/admin/elevators/home/apply 는 2026-11-13 무렵부터
        401 이 나서 (이슈 #8, #9, #10) v1.4.36 이후 뺐어요.
        Call /v2/api/elevator/{down|up} with only access-token, as the
        official app does. The old admin path /v2/admin/elevators/home/apply
        has answered 401 since about 2026-11-13 (issues #8, #9, #10) and was
        removed after v1.4.36.
        """
        base = self.entry.data[CONF_SESSION][CONF_URL]
        path = f"/v2/api/elevator/{direction}"
        headers = {
            "Content-Type": "application/json",
            "access-token": self.entry.data[CONF_SESSION]["access-token"],
            "User-Agent": V2_USER_AGENT,
        }
        try:
            async with self.session.post(url=f"{base}{path}", headers=headers, data=direction) as response:
                resp = await reply_json(response)
                if self.result_after_request(resp) == "ok":
                    LOGGER.info(f"Elevator call successful via {path}")
                else:
                    LOGGER.error(f"Error requesting elevator command: {path} refused: {resp}")
        except Exception as ex:
            LOGGER.error(f"Error requesting elevator command: {path} {why(ex)}")

    def diagnostics_snapshot(self) -> dict:
        """진단과 문제 신고용 상태 / State for diagnostics and problem reports."""
        if self.version == SMART_HOME_1:
            # 1.0 에는 차량, 엘리베이터, 단지 기능, 방 온도 센서가 없어요.
            # 1.0 has no cars, elevator, complex features or room sensors.
            return {
                "kind": "center",
                "version": self.version,
                "status": {k: dict(v) for k, v in self.v1_status.items()},
                "last_bad_reply": dict(self.v1_bad_reply),
                "events": list(self.request_events),
                "devices": len(getattr(self, "devices", {}) or {}),
            }
        return {
            "kind": "center",
            "version": getattr(self, "version", None),
            "features": [
                {"name": f.get("name"), "quantity": f.get("quantity"),
                 **({"division": f["division"]} if f.get("division") else {})}
                for f in self.features_list
                if isinstance(f, dict)
            ],
            "elevator_registered": bool(self.register_elevator),
            "site_features": sorted(self.site_categories or []),
            "lobby_doors": len(self.lobby_doors),
            "reads_backed_off": sorted(self.read_next_try),
            "reads_disabled": sorted(self.reads_disabled),
            "cars": {
                "poll": str(self.car_poll),
                "last_id": self.car_last_id,
                "queued": len(self.car_queue),
            },
            "thermostat": {
                "step": self.thermostat_step,
                "ignored_rows": sorted(self.thermostat_ignored),
            },
            "session_refresh_failures": self.session_refresh_failures,
            "room_sensors": {str(k): v for k, v in self.room_sensors.items()},
            "calls": self.call_counts(),
            "refusal_pause_s": max(0, round(self._hold_until - time.monotonic())),
            "refusals_in_a_row": self._refusals,
            "frequent_reads": sorted(self.frequent_reads),
            "skip_reads": sorted(self.skip_reads),
            "events": list(self.request_events),
            "devices": len(getattr(self, "devices", {}) or {}),
        }

    async def _put_feature(self, device_type: str, room_id: int, data: dict) -> Any:
        """명령 하나를 보내고 응답을 돌려줘요 / Send one command, return the reply.

        전송만 해요. 3.0 은 이것만 바꿔요 (unite3.py).
        Transport only; 3.0 replaces just this (unite3.py).
        """
        url = f"{self.entry.data[CONF_SESSION][CONF_URL]}/v2/api/features/{device_type}/{room_id}/apply"
        headers = {
            "Content-Type": "application/json",
            "User-Agent": V2_USER_AGENT,
            "access-token": self.entry.data[CONF_SESSION]["access-token"],
        }
        async with self.session.put(url=url, headers=headers, json=data) as response:
            return await reply_json(response)

    async def request_feature_command(
        self, device_type: str, room_id: int, unit: str, value: dict | str,
        pulse: bool = False,
    ):
        """Send feature command request.

        pulse 는 듀티 사이클이 보내는 켜기/끄기예요. 로그는 debug 로만 남기고
        바로 다시 읽지 않아요 (끄기는 제어기가 1분 뒤 한 번 읽어 확인해요).
        실패하면 예외를 올려서 제어기가 기다렸다 다시 보내요. 서버가 거절해서
        멈춘 동안에는 끄기만 보내요.
        pulse marks a duty-cycle on/off: logged at debug only and not read
        back at once (the controller checks an off with one read a minute
        later). A failure raises, so the controller waits and tries again.
        While paused after a refusal, only an off goes out.
        """
        if pulse and self.holding() and not str(value).startswith("off"):
            raise ServerReplyError("paused after the complex server refused a request")
        data = {"unit": unit, "state": value}
        
        if device_type == "ventil":
            # 공식 앱(아이파크 스마트홈 2.0 1.5.4)과 같은 요청: 켜기/끄기와
            # 풍량 모두 {"unit": 상태의 unit 이름, "state": on/off/low/mid/high,
            # "mode": ""}. 예전에는 풍량을 앱에 없는 unit "set_percentage" 로
            # 보내서 풍량이 바뀌지 않았습니다 (#13).
            # Same request as the official app (iPark Smart Home 2.0 1.5.4):
            # on/off and speed are both {"unit": the status unit name, "state":
            # on/off/low/mid/high, "mode": ""}. Speed used to go out as unit
            # "set_percentage", which the app never sends, and the speed did
            # not change (#13).
            unit = self.ventil_units.get(room_id, "ventil")
            data = {"unit": unit, "state": value, "mode": ""}
        if device_type == "smartlight":
            data.update({"unit": unit[-1], **value})
        refresh_unit = None
        if device_type == "thermostat" and self.thermostat_division:
            # 공식 앱: thermostat/1 에 {"unit": "room3", "state": "on/23"}.
            # 온도는 설정 단위로 맞춰 "23" 처럼 보내요 (option 이 0.5 면 "23.5").
            # The official app: {"unit": "room3", "state": "on/23"} to
            # thermostat/1, the temperature rounded to the step ("23", or
            # "23.5" when the option is 0.5).
            parts = str(value).split("/")
            if parts[0] not in ("on", "off"):
                # 프리셋은 온도만 보내요: 켜고 그 온도로. / Presets send only
                # a temperature: turn on at that temperature.
                parts = ["on", parts[0]]
            state = parts[0]
            if len(parts) > 1:
                step = self.thermostat_step or 1.0
                try:
                    target = float(parts[1])
                except ValueError:
                    # 설정 온도를 아직 모르면 ("on/None") 보내지 않아요.
                    # No setpoint known yet ("on/None"): send nothing.
                    LOGGER.warning(
                        f"Not setting thermostat room {room_id}: no target temperature ({value})"
                    )
                    return
                # 반올림 (짝수 쪽이 아니라 위로). / Round half up, not to even.
                temp = int(target / step + 0.5) * step
                state = f"{state}/{temp:g}"
            refresh_unit = f"room{room_id}"
            data = {"unit": refresh_unit, "state": state}
            room_id = 1

        try:
            resp = await self._put_feature(device_type, room_id, data)
            self._server_answered()
            result_status = self.result_after_request(resp)
            if result_status == "ok":
                self._refusal_cleared()

            if result_status == "ok" and pulse:
                LOGGER.debug(f"Duty cycle: {data['unit']}={data['state']}")
            elif result_status == "ok":
                LOGGER.info(f"{device_type} in room {room_id} set to {data['unit']}={data['state']}.")
                await self.fetch_feature_status(device_type, room_id, refresh_unit)
                if device_type == "thermostat":
                    # HA 에서 바꾼 방은 5분 뒤 다시 읽어요 (iPark 앱 방식과 같아요).
                    # A room changed from HA is read again in 5 min
                    # (as on the iPark app route).
                    key = self._read_key(device_type, room_id, refresh_unit)
                    self.thermostat_next[key] = min(
                        self.thermostat_next.get(key, 0.0),
                        time.monotonic() + THERMOSTAT_POLL_SECONDS,
                    )
            elif pulse:
                raise ServerReplyError(f"result {result_status!r}: {resp}")
            else:
                LOGGER.warning(
                    f"Failed to set {device_type} in room {room_id} to "
                    f"{data['unit']}={data['state']}. Response: {resp}"
                )
        except Exception as ex:
            if server_down(ex):
                self._server_failed(why(ex))
            if pulse:
                # 제어기가 남기고 다시 보내요 / The controller logs and retries.
                raise
            LOGGER.error(
                f"Error setting {device_type} in room {room_id} to "
                f"{data['unit']}={data['state']}: {why(ex)}"
            )

    async def fetch_feature_status(
        self, feature_name: str, room_id: int, unit: str | None = None
    ):
        """Fetch status of a specific feature (one unit of it, if given)."""
        if not await self._fetch_feature_status(feature_name, room_id, unit):
            if self._read_key(feature_name, room_id, unit) not in self.read_next_try:
                self._retry_feature_status(feature_name, room_id, unit)

    @staticmethod
    def _read_key(feature_name: str, room_id: int, unit: str | None) -> str:
        return f"{feature_name}/{room_id}" + (f"/{unit}" if unit else "")

    def read_due(self, key: str) -> bool:
        """백오프 중이 아니면 참 / True unless the read is backed off."""
        return time.monotonic() >= self.read_next_try.get(key, 0.0)

    def _note_read_result(
        self, key: str, feature_name: str, ok: bool | None, give_up: bool = False
    ) -> None:
        """읽기 결과로 백오프를 정해요 / Update the backoff from a read's result.

        ok 가 None 이면 서버 쪽 실패라 기기 탓으로 세지 않아요. give_up 이면
        한 번도 안 읽힌 것은 HA 를 다시 시작할 때까지 더 묻지 않아요.
        ok None is a server-side failure and does not count against the
        device. With give_up, a read that has never worked stops until Home
        Assistant restarts (a command that reads it back successfully
        brings it back).
        """
        if ok:
            self.read_ever_ok.add(key)
            self.read_fail_streak.pop(key, None)
            if self.read_next_try.pop(key, None) is not None:
                LOGGER.info(f"{feature_name} ({key}) answered, back to normal reads")
            return
        if ok is None or key in self.read_ever_ok:
            return
        streak = self.read_fail_streak.get(key, 0) + 1
        self.read_fail_streak[key] = streak
        if streak < READ_BACKOFF_THRESHOLD:
            return
        first = key not in self.read_next_try
        if give_up:
            self.read_next_try[key] = math.inf
            if first:
                LOGGER.warning(
                    f"{feature_name} ({key}) has never answered ({streak} failed "
                    "reads); not reading it again until Home Assistant restarts"
                )
            return
        self.read_next_try[key] = time.monotonic() + READ_BACKOFF_SECONDS
        (LOGGER.info if first else LOGGER.debug)(
            f"{feature_name} ({key}) has never answered ({streak} failed reads), "
            f"reading it once every {READ_BACKOFF_SECONDS // 60} min from now on"
        )

    def _retry_feature_status(
        self, feature_name: str, room_id: int, unit: str | None
    ) -> None:
        """실패한 읽기를 1분 뒤 한 번 다시 해요 / Retry a failed read once, a minute later."""
        key = self._read_key(feature_name, room_id, unit)
        if key in self.feature_status_retry or self.holding():
            return

        @callback
        def _retry(_now) -> None:
            self.feature_status_retry.pop(key, None)
            if self.holding():
                return
            self.hass.async_create_task(
                self._fetch_feature_status(feature_name, room_id, unit, retry=True)
            )

        self.feature_status_retry[key] = async_call_later(
            self.hass, FEATURE_STATUS_RETRY_SECONDS, _retry
        )

    def _note_read_failure(
        self, key: str, feature_name: str, reason: str, retry: bool
    ) -> None:
        """읽기 실패를 남겨요 / Log a failed read.

        첫 실패는 1분 뒤 다시 읽는다고만 남겨요 (시작 직후 흔해요). 다시 읽어도
        실패하면 오류 하나, 복구될 때까지 나머지는 debug 예요.
        The first failure only says it will retry in a minute (common right
        after startup). If the retry fails too, one error; everything after
        that is debug until it recovers.
        """
        if not self.server_available or key in self.feature_status_failed or (
            not retry and key in self.feature_status_retry
        ):
            LOGGER.debug(f"Still failing to get {feature_name} status ({key}): {reason}")
        elif retry:
            self.feature_status_failed.add(key)
            # 한 번도 안 된 기기는 경고만 / Only a warning for one that never worked.
            (LOGGER.error if key in self.read_ever_ok else LOGGER.warning)(
                f"Failed to get {feature_name} status ({key}), "
                f"also on the retry a minute later: {reason}"
            )
        else:
            LOGGER.info(
                f"Couldn't read {feature_name} status ({key}), "
                f"retrying in {FEATURE_STATUS_RETRY_SECONDS} s: {reason}"
            )

    async def _fetch_feature_status(
        self, feature_name: str, room_id: int, unit: str | None = None,
        retry: bool = False,
    ) -> bool:
        """Read one feature's status; False if the read failed."""
        ok = await self._read_feature_status(feature_name, room_id, unit, retry)
        self._note_read_result(
            self._read_key(feature_name, room_id, unit), feature_name, ok,
            # 난방은 서버가 잠깐 이상해도 계속 물어요 / Heating keeps the hourly read.
            give_up=feature_name != "thermostat",
        )
        return bool(ok)

    # ------------------------------------------------------------ outages

    @callback
    def _server_failed(self, reason: str) -> None:
        """서버가 안 받아 준 요청 / A request the server did not take."""
        if self._down_since is None:
            self._down_since = time.monotonic()
        self._down_reason = reason

    @callback
    def _server_answered(self) -> None:
        """서버가 답했어요 (기기 실패라도) / The server replied, even if a
        device did not."""
        self._down_since = None
        if self.server_available:
            return
        self.server_available = True
        LOGGER.info("The complex server answers again")
        async_clear_unavailable(self.hass, self.entry)
        self._outage_changed()

    @callback
    def _check_outage(self, _now=None) -> None:
        """오래 안 되면 사용 불가와 알림 / Unavailable, with a notification,
        after a long outage; _server_answered undoes it."""
        since = self._down_since
        if (
            not self.server_available
            or since is None
            or time.monotonic() - since < OUTAGE_GRACE_SECONDS
        ):
            return
        self.server_available = False
        self.outages += 1
        reason = self._login_refused or self._down_reason
        LOGGER.warning(
            f"No good reply from the complex server for "
            f"{int((time.monotonic() - since) // 60)} min, marking entities "
            f"unavailable: {reason}"
        )
        async_notify_unavailable(self.hass, self.entry, reason)
        self._outage_changed()

    @callback
    def _outage_changed(self) -> None:
        for device in list(self.devices.values()):
            device.update_callbacks()

    # ------------------------------------------------------------ refusals

    def holding(self) -> bool:
        """서버가 거절해서 멈춘 중인가 / Paused after the server refused us?"""
        return time.monotonic() < self._hold_until

    @callback
    def _refused(self, status: int) -> None:
        """서버가 요청을 거절했어요 / The server refused a request.

        다시 묻지 않고 모두 멈춰요. 멈춘 동안 이미 나간 요청이 또 거절돼도
        세지 않아요. 끝나면 토큰을 새로 받고 다시 시작해요.
        Everything stops instead of asking again. Requests already in flight
        that are refused during the pause don't count. At the end the token
        is renewed and reads start again.
        """
        if self.holding():
            return
        wait = REFUSAL_HOLD_SECONDS[min(self._refusals, len(REFUSAL_HOLD_SECONDS) - 1)]
        self._refusals += 1
        self._hold_until = time.monotonic() + wait
        LOGGER.warning(
            f"The complex server refused a request (HTTP {status}). Pausing "
            f"every read and command for {wait // 60} min, except closing a "
            "valve that is open; each refusal in a row waits longer"
        )
        if self._hold_unsub is not None:
            self._hold_unsub()
        self._hold_unsub = async_call_later(self.hass, wait, self._end_hold)

    @callback
    def _end_hold(self, _now=None) -> None:
        self._hold_unsub = None
        self.hass.async_create_task(self._resume_after_hold())

    async def _resume_after_hold(self) -> None:
        """멈춘 뒤 토큰부터 새로 받아요 / After a pause, renew the token first.

        다시 거절하면 _refused 가 더 길게 멈춰요.
        If that is refused too, _refused pauses for longer.
        """
        if self._refresh_session_fn is not None:
            await self._refresh_session_fn()
        if not self.holding():
            LOGGER.info("Resuming reads after the server's refusal")

    def _refusal_cleared(self) -> None:
        """거절 없이 답을 받았어요 / A good reply: the next refusal starts
        from the shortest pause again."""
        if self._refusals and not self.holding():
            self._refusals = 0

    # ------------------------------------------------------------ call counts

    def _count_call(self) -> None:
        now = datetime.now().timestamp()
        self.call_times.append(now)
        cutoff = now - CALL_HISTORY_SECONDS
        while self.call_times and self.call_times[0] < cutoff:
            self.call_times.popleft()

    def call_counts(self) -> dict[str, Any]:
        """진단용 요청 수 / Request counts for diagnostics: the last hour, the
        last 24 h, and each of the last 24 clock hours (local time)."""
        now = datetime.now().timestamp()
        cutoff = now - CALL_HISTORY_SECONDS
        times = [t for t in self.call_times if t >= cutoff]
        by_hour: dict[str, int] = {}
        for t in times:
            hour = datetime.fromtimestamp(t).strftime("%m-%d %H:00")
            by_hour[hour] = by_hour.get(hour, 0) + 1
        return {
            "last_hour": sum(1 for t in times if t >= now - 3600),
            "last_24h": len(times),
            "by_hour": by_hour,
        }

    # ------------------------------------------------------------ frequent reads

    def _thermostat_interval(self, key: str) -> float:
        """이 방을 다음에 읽기까지 (초) / Seconds until this room is read again.

        아직 한 번도 안 읽힌 방은 5분 (백오프가 따로 늘려요), 자주 읽기에 고른
        방은 그 간격, 꺼졌거나 방 센서로 듀티 사이클 중인 방은 2시간, 나머지는 30분이에요.
        A room never read yet tries again in 5 min (the backoff stretches
        that), a room picked for frequent reads uses that interval, a room that
        is off or duty-cycled on a room sensor 2 hours, and every other 30 min.
        """
        if key not in self.read_ever_ok:
            return THERMOSTAT_POLL_SECONDS
        if key in self.frequent_reads:
            return self.frequent_s
        if self._room_quiet(key):
            return THERMOSTAT_QUIET_SECONDS
        return THERMOSTAT_READ_SECONDS

    def _room_quiet(self, key: str) -> bool:
        """2시간에 한 번 읽어도 되는 방인가 / May this room be read only
        every 2 hours? True when it is off (a duty-cycle room: paused), or
        duty-cycled on a room sensor, whose check reads keep it fresh."""
        room = key.rsplit("/room", 1)[-1] if "/room" in key else ""
        if not room.isdigit():
            return False
        number = int(room)
        if self.duty_cycle.has_preset(number):
            st = self.duty_cycle.get_room(number)
            return bool(st and st.paused) or number in self.room_sensors
        device = getattr(self, "devices", {}).get(f"{BRAND_PREFIX}_thermostat_{number}")
        state = device.info.state if device is not None else None
        return isinstance(state, dict) and state.get(ATTR_HVAC_MODE) == HVACMode.OFF

    async def read_due_frequent(self, _now=None) -> None:
        """자주 읽기로 고른 기기 (온도조절기 밖) / The devices picked for
        frequent reads, other than thermostats."""
        if self.frequent_running or self.holding() or not self.frequent_other:
            return
        self.frequent_running = True
        try:
            now = time.monotonic()
            due = [
                read for read in self.frequent_other
                if (key := self._read_key(*read)) not in self.feature_status_retry
                and now >= self.frequent_next.get(key, 0.0)
                and self.read_due(key)
                and self._read_wanted(*read)
            ]
            for index, read in enumerate(due):
                if self.holding():
                    break
                if index:
                    await asyncio.sleep(READ_GAP_SECONDS)
                await self.fetch_feature_status(*read)
                self.frequent_next[self._read_key(*read)] = time.monotonic() + self.frequent_s
        finally:
            self.frequent_running = False

    @callback
    def start_refresh(self) -> tuple[str, int] | None:
        """'지금 새로 읽기' 버튼 / The "Refresh now" button.

        시작했으면 None, 아니면 (이유, 남은 분)이에요. 읽기는 뒤에서 해요.
        None once started, else (reason, minutes left). The reads run in the
        background, spaced out like the regular ones.
        """
        now = time.monotonic()
        if self.holding():
            return "refresh_paused", math.ceil((self._hold_until - now) / 60)
        if now < self.refresh_next:
            return "refresh_too_soon", math.ceil((self.refresh_next - now) / 60)
        if not (self.other_reads or self.thermostat_reads):
            return "refresh_not_ready", 0
        self.refresh_next = now + REFRESH_COOLDOWN_SECONDS
        self.entry.async_create_background_task(
            self.hass, self._refresh_devices(), "bestin refresh"
        )
        return None

    async def _refresh_devices(self) -> None:
        """기기와 방을 모두 한 번씩 읽어요 / Read every device and room once.

        에너지와 차량은 빼요. 읽지 않기로 한 기기와 백오프 중인 기기도 빼요.
        Not energy or cars, nor devices set not to be read or backed off.
        """
        for key in (self._read_key(*r) for r in self.thermostat_reads):
            self.thermostat_next[key] = 0.0
        await self.read_due_thermostats()
        for read in list(self.other_reads):
            key = self._read_key(*read)
            if (
                key in self.feature_status_retry
                or not self.read_due(key)
                or not self._read_wanted(*read)
            ):
                continue
            await asyncio.sleep(READ_GAP_SECONDS)
            if self.holding():
                return
            await self.fetch_feature_status(*read)
            if key in self.frequent_reads:
                self.frequent_next[key] = time.monotonic() + self.frequent_s

    def frequent_read_choices(self, korean: bool = False) -> dict[str, str]:
        """자주 읽기 옵션의 선택지 (읽기 키 -> 이름) / The frequent-read
        option's choices, read key -> name."""
        choices: dict[str, str] = {}
        for name, room_id, unit in [*self.other_reads, *self.thermostat_reads]:
            label = READ_LABELS.get(name, (name, name))[0 if korean else 1]
            if unit and unit.startswith("room"):
                room = unit[4:]
                label = f"{label} {room}번 방" if korean else f"{label}, room {room}"
            elif room_id != 1 or sum(1 for r in self.other_reads if r[0] == name) > 1:
                label = f"{label} {room_id}"
            choices[self._read_key(name, room_id, unit)] = label
        return choices

    def estimate_calls_per_hour(self, options: dict[str, Any]) -> int:
        """이 설정이면 시간당 요청 수 (대략) / About how many requests an hour
        these options make. Duty-cycled rooms count the pulses their current
        duty calls for, each an on, an off and the check read."""
        scan = options.get(CONF_SCAN_INTERVAL, DEFAULT_V2_SCAN_INTERVAL) or DEFAULT_V2_SCAN_INTERVAL
        skip = {str(k) for k in (options.get(CONF_SKIP_READS) or [])}
        frequent = {str(k) for k in (options.get(CONF_FREQUENT_READS) or [])} - skip
        per_hour_frequent = 60 / clamp_frequent_minutes(
            options.get(CONF_FREQUENT_MINUTES, DEFAULT_FREQUENT_MINUTES)
        )
        car_poll = options.get(CONF_CAR_POLL, DEFAULT_CAR_POLL)
        others = [
            k for r in self.other_reads
            if (k := self._read_key(*r)) not in skip and self._read_wanted(*r)
        ]
        rooms = [
            k for r in self.thermostat_reads
            if (k := self._read_key(*r)) not in skip and self._read_wanted(*r)
        ]
        per_hour_scan = 60 / max(float(scan), 1.0)
        calls = per_hour_scan * sum(1 for k in others if k not in frequent)
        # 차량 엔티티를 껐으면 읽지 않아요 / A disabled car entity isn't read.
        if car_poll != CAR_POLL_OFF and not self._car_entity_disabled():
            calls += 3600 / CAR_FAST_POLL_SECONDS if car_poll == CAR_POLL_FAST else per_hour_scan
        calls += per_hour_frequent * sum(1 for k in [*others, *rooms] if k in frequent)
        calls += sum(
            3600 / (THERMOSTAT_QUIET_SECONDS if self._room_quiet(k) else THERMOSTAT_READ_SECONDS)
            for k in rooms if k not in frequent
        )
        calls += self.duty_cycle.pulses_per_hour() * 3
        if self.site_energy and self._energy_wanted():
            energy = options.get(CONF_ENERGY_READS, DEFAULT_ENERGY_READS)
            calls += 2 / 24 if energy == ENERGY_READS_DAILY else 2
        calls += 60 / V2_ACCOUNT_REFRESH_MINUTES
        return round(calls)

    async def _get_feature_reply(
        self, feature_name: str, room_id: int, unit: str | None
    ) -> Any:
        """한 기능의 상태 응답 (2.0 모양) / One feature's status reply, 2.0-shaped.

        전송만 해요. 3.0 은 이것만 바꿔요 (unite3.py). HTTP 오류면
        ServerReplyError 로 서버가 보낸 본문을 알려요.
        Transport only; 3.0 replaces just this (unite3.py). An HTTP error
        raises ServerReplyError carrying the server's body.
        """
        url = f"{self.entry.data[CONF_SESSION][CONF_URL]}/v2/api/features/{feature_name}/{room_id}/apply"
        headers = {
            "Content-Type": "application/json",
            "User-Agent": V2_USER_AGENT,
            "access-token": self.entry.data[CONF_SESSION]["access-token"],
        }
        params = {"unit": unit} if unit else None
        async with self.session.get(url=url, headers=headers, params=params) as response:
            return await reply_json(response)

    async def _read_feature_status(
        self, feature_name: str, room_id: int, unit: str | None, retry: bool
    ) -> bool | None:
        ok = False
        key = self._read_key(feature_name, room_id, unit)
        try:
            resp = await self._get_feature_reply(feature_name, room_id, unit)
        except Exception as ex:
            # 상태 줄만으로는 이유를 알 수 없어서 서버가 보낸 본문을 남겨요
            # (예: 월패드 연결 시간 초과). The status line alone says
            # nothing; the body does (e.g. a timeout reaching the wallpad).
            down = server_down(ex)
            if down:
                self._server_failed(why(ex))
            else:
                self._server_answered()
            self._note_read_failure(key, feature_name, why(ex), retry)
            return None if down else False
        self._server_answered()
        try:
            result_status = self.result_after_request(resp)
            if result_status == "ok":
                self._refusal_cleared()

            if result_status == "ok":
                if key in self.feature_status_failed:
                    self.feature_status_failed.discard(key)
                    LOGGER.info(f"{feature_name} status read recovered ({key})")
                elif retry:
                    LOGGER.debug(f"{feature_name} status read on the retry ({key})")
                LOGGER.debug(f"Fetched feature status: {resp}")
                ok = True
                if feature_name == "smartlight":
                    units = [
                        unit for map in resp["map"]
                        if map["units"] is not None
                        for unit in map["units"]
                    ]
                else:
                    units = resp["units"]
                
                self._apply_feature_units(feature_name, room_id, units)
            else:
                # 공식 앱도 result:fail 에 알림을 띄워요. 클라우드가 기기에
                # 닿지 못했다는 뜻이에요.
                # The official app alerts on result:fail too: the cloud
                # could not reach the device.
                self._note_read_failure(
                    key, feature_name,
                    "the cloud couldn't reach the device (result: fail; the "
                    f"official app shows an error too). Response: {resp}",
                    retry,
                )
        except Exception as ex:
            if ok:
                LOGGER.error(f"Error reading {feature_name} status ({key}): {why(ex)}")
            else:
                self._note_read_failure(
                    key, feature_name, why(ex), retry
                )
        return ok

    def _apply_feature_units(
        self, feature_name: str, room_id: int, units: list[dict]
    ) -> None:
        """읽은 unit 들을 기기 상태로 넣어요 / Put read units into device state.

        3.0 의 MQTT 알림도 같은 모양으로 바꿔서 여기로 보내요 (unite3.py).
        3.0 MQTT pushes come here too, reshaped the same way (unite3.py).
        """
        for unit in units:
            if feature_name == "smartlight":
                unit_last = unit["unit"]
                unit_state = {
                    ATTR_STATE: unit["state"] == "on",
                    ColorMode.BRIGHTNESS: int(unit["dimming"]) if unit["dimming"] != "null" else None,
                    ColorMode.COLOR_TEMP: int(unit["color"]) if unit["color"] != "null" else None,
                }
            else:
                unit_last = unit["unit"][-1]
                unit_state = unit["state"]
                if feature_name == "ventil":
                    self.ventil_units[room_id] = unit["unit"]
                    # 공식 앱: 막 켠 뒤의 "on" 은 미풍, "unknown" 은
                    # 꺼짐으로 보입니다. The official app shows the
                    # "on" reported right after power-on as low and
                    # "unknown" as off.
                    unit_state = {"on": SPEED_STR_LOW, "unknown": "off"}.get(
                        unit_state, unit_state
                    )

            if feature_name in ["light", "smartlight", "livinglight", "gas", "doorlock"]:
                self._parse_common_status(feature_name, room_id, unit_last, unit_state)
            if feature_name == "doorlock":
                self.doorlock_units[room_id] = unit["unit"]
                self.doorlock_states[room_id] = unit_state
            if feature_name == "mode":
                # 서버 상태 그대로 둬요: "normal" (해제), "unoccupied"
                # (외출방범), "occupied" (재택방범). 알람 패널이 바꿔 보여요.
                # Kept as the server says it: "normal" (off),
                # "unoccupied" (away), "occupied" (at-home
                # security). The alarm panel maps it.
                self.mode_units[room_id] = unit["unit"]
                self.mode_states[room_id] = unit_state
                self.set_device("mode", room_id, None, unit_state)
                continue
            if hasattr(self, name := f"_parse_{feature_name}_status"):
                getattr(self, name)(room_id, unit_last, unit_state)

    async def process_features(self, features: list[dict]):
        """Process a list of features."""
        reads: list[tuple[str, int, str | None]] = []
        thermostat_reads: list[tuple[str, int, str | None]] = []
        for feature in features:
            if feature["name"] == "sensor":
                continue
            if feature["quantity"] == 0:
                LOGGER.debug(f"Skipping feature '{feature['name']}' with quantity 0")
                continue
            
            if feature["name"] == "thermostat":
                try:
                    step = float(feature.get("option") or 0)
                except (TypeError, ValueError):
                    step = 0
                # option 이 없으면: 방별(division) 단지는 정수만 받아요 (한 단지는
                # "on/23.5" 에 result:fail). 다른 단지는 예전처럼 0.5 예요.
                # No option: per-room (division) complexes take whole degrees
                # (one fails "on/23.5"); other complexes keep 0.5 as before.
                if step > 0:
                    self.thermostat_step = step
                elif feature.get("division"):
                    self.thermostat_step = 1.0
                else:
                    self.thermostat_step = None
            if feature["name"] == "thermostat" and feature.get("division"):
                # 방마다 따로 읽어요: thermostat/1?unit=room1 ... (공식 앱의
                # get_withParams_State). thermostat/1 만 물으면 result:fail 이에요.
                # Read each room: thermostat/1?unit=room1 ... (the official
                # app's get_withParams_State). Plain thermostat/1 says fail.
                self.thermostat_division = int(feature["division"])
                thermostat_reads.extend(
                    ("thermostat", 1, f"room{r}")
                    for r in range(1, self.thermostat_division + 1)
                    # 방이 아닌 줄은 다시 읽지 않아요. / Non-room rows aren't read again.
                    if str(r) not in self.thermostat_ignored
                )
                continue
            if any(name in feature["name"] for name in ("livinglight", "thermostat")):
                quantity = 2
            else:
                quantity = feature["quantity"] + 1
            target = thermostat_reads if feature["name"] == "thermostat" else reads
            target.extend((feature["name"], i, None) for i in range(1, quantity))

        # 자주 읽기로 고른 것은 따로 차례를 둬요 (read_due_frequent).
        # Reads picked for frequent reads keep their own schedule.
        self.other_reads = list(reads)
        self.frequent_other = [
            r for r in reads if self._read_key(*r) in self.frequent_reads
        ]
        # 백오프 중인 읽기는 건너뛰어요. / Skip backed-off reads.
        reads = [
            r for r in reads
            if self.read_due(key := self._read_key(*r)) and key not in self.frequent_reads
            and self._read_wanted(*r)
        ]
        # 한 번에 하나씩, 사이를 두고 읽어요. / One read at a time, spaced out.
        for index, (name, room_id, unit) in enumerate(reads):
            if self.holding():
                return
            if index:
                await asyncio.sleep(READ_GAP_SECONDS)
            await self.fetch_feature_status(name, room_id, unit)

        # 온도조절기는 따로 차례를 봐요. 처음에는 모두 차례예요.
        # Thermostats go by their own schedule; at first every room is due.
        self.thermostat_reads = thermostat_reads
        if thermostat_reads:
            if reads:
                await asyncio.sleep(READ_GAP_SECONDS)
            await self.read_due_thermostats()

    def _thermostat_heating(self, unit: str | None) -> bool:
        """이 읽기의 방이 난방 중인가 / Is the room of this read heating?

        방별 읽기(unit="room3")는 그 방, 전체 읽기는 어느 방이든요.
        A per-room read (unit="room3") checks that room; a whole read, any room.
        """
        room = unit[4:] if unit and unit.startswith("room") else None
        # 듀티 사이클 방은 꺼진 구간에도 난방 중으로 쳐요 (iPark 앱 방식과 같아요).
        # A duty-cycled room counts as heating even in its off phase.
        if room is not None and room.isdigit():
            if self.duty_cycle.has_preset(int(room)):
                return True
        elif self.duty_cycle.any_active():
            return True
        prefix = f"{BRAND_PREFIX}_thermostat_"
        for device_id, device in getattr(self, "devices", {}).items():
            if not device_id.startswith(prefix):
                continue
            if room is not None and device_id[len(prefix):] != room:
                continue
            state = device.info.state
            if isinstance(state, dict) and state.get(ATTR_HVAC_MODE) == HVACMode.HEAT:
                return True
        return False

    async def read_due_thermostats(self, _now=None) -> None:
        """차례가 된 온도조절기만 읽어요 / Read the thermostats that are due.

        간격은 _thermostat_interval 이 정해요. 서버가 거절해서 멈춘 동안에는
        읽지 않아요.
        _thermostat_interval sets the spacing. Nothing is read while paused
        after a refusal.
        """
        if self.holding():
            return
        if self.thermostat_running:
            LOGGER.debug("Thermostat reads still running, skipping")
            return
        self.thermostat_running = True
        try:
            now = time.monotonic()
            due = [
                read for read in self.thermostat_reads
                if (key := self._read_key(*read)) not in self.feature_status_retry
                and now >= self.thermostat_next.get(key, 0.0)
                and self.read_due(key)
                and self._read_wanted(*read)
            ]
            for index, read in enumerate(due):
                if self.holding():
                    break
                if index:
                    await asyncio.sleep(READ_GAP_SECONDS)
                await self.fetch_feature_status(*read)
                key = self._read_key(*read)
                self.thermostat_next[key] = time.monotonic() + self._thermostat_interval(key)
        finally:
            self.thermostat_running = False

    async def read_energy_on_the_hour(self, _now=None) -> None:
        """매시 10분 에너지 읽기 / The energy read at 10 past each hour.

        단지 서버가 매시 7분쯤 값을 올려요 (iPark 앱 방식과 같은 시각).
        The complex server posts new values about 7 past (the same time as
        on the iPark app route).
        """
        if not self.site_energy or not self._energy_wanted():
            return
        if self.energy_reads != ENERGY_READS_DAILY:
            if not self.holding():
                await self.fetch_v2_energy()
            return
        # 하루 한 번: 0시 10분에 읽고, 전날 읽은 행과 같으면 (서버가 아직 안
        # 올림) 한 시간 뒤 다시 읽어요. 일별 기록은 행이 바뀌었을 때만 읽어요.
        # Once a day: read at 00:10; a row the same as the previous read (the
        # server hasn't posted yet) is read again an hour later. The daily
        # rows are read only once the row has changed.
        if (_now or datetime.now()).hour == ENERGY_DAILY_HOUR:
            self._energy_pending = True
            self._energy_tries = 0
        if not self._energy_pending or self.holding():
            return
        before = self._energy_row_seen
        if await self._fetch_v2_energy() and self._energy_row_seen != before:
            self._energy_pending = False
            await self._fetch_v2_daily_energy()
            return
        self._energy_tries += 1
        if self._energy_tries > ENERGY_DAILY_RETRIES:
            self._energy_pending = False
            LOGGER.info(
                "Energy figures still the same as the day before after "
                f"{ENERGY_DAILY_RETRIES} tries; reading again tomorrow at 00:10"
            )
            return
        LOGGER.debug("Energy figures not posted yet; reading again in an hour")

    def _energy_wanted(self) -> bool:
        """에너지 엔티티를 모두 껐으면 거짓 / False when every energy entity
        is disabled."""
        return self._read_wanted("energy", 1, None)

    def _read_wanted(self, name: str, room_id: int, unit: str | None) -> bool:
        """이 읽기가 채우는 엔티티를 모두 껐으면 거짓 / False when every
        entity this read feeds is disabled in HA.

        엔티티가 하나도 없으면 (처음 읽기 전) 참이에요. 다시 켜면 HA 가 항목을
        다시 불러와서 바로 읽어요.
        True when there are no entities yet (before the first read). Enabling
        one again makes HA reload the entry, which reads it at once.
        """
        number = unit[4:] if unit and unit.startswith("room") else room_id
        base = f"{BRAND_PREFIX}_{name}_{number}"
        key = self._read_key(name, room_id, unit)
        if key in self.skip_reads:
            return False
        try:
            entries = er.async_entries_for_config_entry(
                er.async_get(self.hass), self.entry.entry_id
            )
        except Exception:  # noqa: BLE001
            return True
        hash_suffix = f"-{self.get_short_hash(self.hub_id)}"
        found = False
        for entry in entries:
            uid = entry.unique_id or ""
            if not uid.startswith(base):
                continue
            rest = uid[len(base):]
            if rest.endswith(hash_suffix):
                rest = rest[: -len(hash_suffix)]
            # 다른 번호 (room1 과 room10) 나 딸린 엔티티 (밸브 시간 등) 는 빼요.
            # Skip other numbers (1 vs 10) and add-on entities (valve time etc.).
            if (rest and not rest.startswith("_")) or "-" in rest:
                continue
            found = True
            if not entry.disabled:
                self.reads_disabled.discard(key)
                return True
        if not found:
            return True
        if key not in self.reads_disabled:
            self.reads_disabled.add(key)
            LOGGER.info(f"Not reading {key}: all its entities are disabled")
        return False

    def _track_room_sensors(self) -> None:
        """고른 방 온도 센서를 따라가요 / Follow the mapped room sensors.

        센서 값은 바뀔 때마다 바로 반영돼서 단지 서버에 요청을 더 하지 않아요.
        Sensor changes apply as they happen, with no extra server requests.
        """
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

    def _seed_room(self, room: int, device_key: str) -> None:
        """방 하나의 월패드 차이를 기록에서 배우기 시작 / Start learning one
        room's wallpad difference from the recorder (once per sensor)."""
        self._seeded_rooms.add(room)
        device = self.devices.get(device_key)
        climate = (
            er.async_get(self.hass).async_get_entity_id(
                "climate", DOMAIN, device.unique_id
            )
            if device is not None
            else None
        )
        self.hass.async_create_task(
            seed_room_history(
                self.hass, self.duty_cycle, room, self.room_sensors[room], climate
            )
        )

    def room_settings(self) -> tuple[bool, bool]:
        """기기 페이지에 둘 방별 설정 / Per-room settings for the device page:
        (thermometer, valve open time). Both are for the rooms that duty
        cycle: every 1.0 room, and per-room (division) 2.0 thermostats."""
        return self.duty_capable, self.duty_capable

    @property
    def duty_capable(self) -> bool:
        """듀티 사이클을 하나 / Does this home duty cycle? 1.0 rooms always;
        2.0 only with per-room (division) thermostats."""
        return self.version == SMART_HOME_1 or bool(self.thermostat_division)

    @property
    def _room_type(self) -> str:
        """방 온도조절기 종류 / The room thermostat's device type: 1.0 says
        temper, 2.0 thermostat."""
        return "temper" if self.version == SMART_HOME_1 else "thermostat"

    def set_room_sensor(self, room: int, entity_id: str | None) -> None:
        """기기 페이지에서 방 온도계를 바꿈 / The device page picked a room's
        thermometer (None = the wallpad). Applies at once, no reload."""
        if self.room_sensors.get(room) == entity_id:
            return
        device = self.devices.get(f"{BRAND_PREFIX}_{self._room_type}_{room}")
        if entity_id:
            self.room_sensors[room] = entity_id
            if device is not None and isinstance(device.info.state, dict):
                # 월패드 값을 남겨 둬야 다시 월패드로 돌아갈 수 있어요.
                # Keep the wallpad's reading, so going back to it works.
                state = device.info.state
                state.setdefault("wallpad_temperature", state.get(ATTR_CURRENT_TEMPERATURE))
                state["temperature_sensor"] = entity_id
            # 다른 센서라 배운 차이는 버려요 / A different sensor: drop
            # what was learned about the old one.
            self.duty_cycle.clear_sensor(room)
            self._seeded_rooms.discard(room)
            self._follow_room_sensor(room)
            self._apply_room_sensor(room, self.hass.states.get(entity_id))
            return
        self.room_sensors.pop(room, None)
        self._follow_room_sensor(room)
        self.duty_cycle.clear_sensor(room)
        self._seeded_rooms.discard(room)
        if device is None or not isinstance(device.info.state, dict):
            return
        state = dict(device.info.state)
        state.pop("temperature_sensor", None)
        wallpad = state.pop("wallpad_temperature", None)
        if wallpad is not None:
            state[ATTR_CURRENT_TEMPERATURE] = wallpad
        self.set_device(self._room_type, room, None, state)

    @callback
    def _room_sensor_changed(self, event: Event) -> None:
        entity_id = event.data["entity_id"]
        for room, mapped in self.room_sensors.items():
            if mapped == entity_id:
                self._apply_room_sensor(room, event.data.get("new_state"))

    def _apply_room_sensor(self, room: int, sensor_state) -> None:
        self.duty_cycle.set_sensor_temp(room, *room_sensor_reading(sensor_state))
        device = self.devices.get(f"{BRAND_PREFIX}_{self._room_type}_{room}")
        if device is None or not isinstance(device.info.state, dict):
            return  # 첫 읽기 전이에요. 읽기가 값을 넣어요. / Before the first read.
        state = device.info.state
        shown = room_temperature(
            self.hass, self.duty_cycle.room_temp(room),
            state.get("wallpad_temperature"),
            state.get(ATTR_CURRENT_TEMPERATURE),
        )
        self.set_device(self._room_type, room, None, {**state, ATTR_CURRENT_TEMPERATURE: shown})

    # ------------------------------------------------------------------
    # 슬로우 듀티 사이클 / Slow duty cycle (1.0 rooms, per-room 2.0 thermostats)
    # ------------------------------------------------------------------

    async def _send_duty_pulse(self, room: int, ctrl: str) -> None:
        """제어기가 보내는 켜기/끄기 / An on/off pulse from the controller."""
        await self._send_room(room, ctrl, pulse=True)

    async def _send_room(self, room: int, ctrl: str, pulse: bool = False) -> None:
        """방 하나에 "on/23" 같은 명령 / Send "on/23"-style to one room."""
        if self.version == SMART_HOME_1:
            # 1.0 은 0.5 도 단위예요. 보내는 온도는 그 단위로 맞춰요.
            # 1.0 takes 0.5 degree steps; the setpoint sent is rounded to that.
            verb, _, temp = ctrl.partition("/")
            try:
                ctrl = f"{verb}/{round(float(temp) * 2) / 2:g}"
            except ValueError:
                pass
            await self.request_home_device(
                "temper", room, f"room{room}", ctrl, pulse=pulse
            )
            return
        await self.request_feature_command(
            "thermostat", room, f"room{room}", ctrl, pulse=pulse
        )

    async def _read_room_now(self, room: int) -> None:
        """끈 뒤 확인 읽기 / The check read after an off. On 2.0 it counts as
        the room's regular read, so the next one is a full interval away."""
        if self.version == SMART_HOME_1:
            await self.fetch_device_status("temper", room)
            return
        if self.holding():
            return
        await self.fetch_feature_status("thermostat", 1, f"room{room}")
        key = self._read_key("thermostat", 1, f"room{room}")
        self.thermostat_next[key] = time.monotonic() + self._thermostat_interval(key)

    async def read_duty_rooms(self, _now=None) -> None:
        """1.0: 프리셋이 걸린 방을 5분마다 읽어요 / 1.0: read the rooms on a
        preset every 5 min (the normal poll is every 30 min), so the wallpad
        reading and changes at the wall stay fresh, as on 2.0."""
        for room in sorted(self.duty_cycle.rooms):
            if self.duty_cycle.has_preset(room):
                await self.fetch_device_status("temper", room)

    def _duty_fields(self, room: int) -> dict:
        """방 상태에 넣을 프리셋과 듀티 사이클 값 / Preset and duty-cycle
        fields for a room's state (as on the iPark app route)."""
        st = self.duty_cycle.get_room(room)
        fields: dict[str, Any] = {"preset_mode": st.preset if st else PRESET_NONE}
        if st is None:
            return fields
        telemetry = self.duty_cycle.telemetry(room)
        if telemetry:
            fields.update(telemetry)
        if self.duty_cycle.has_preset(room):
            # 켜는 구간에는 월패드가 올린 온도를 보여 주니 사용자 온도로 바꿔요.
            # 쉬는 프리셋도 기억한 목표를 보여 줘요.
            # The wallpad echoes the raised pulse setpoint; show the user's,
            # also for a paused preset.
            fields[SERVICE_SET_TEMPERATURE] = st.user_setpoint
        return fields

    def _set_thermostat_fields(self, room: int, **fields: Any) -> None:
        """읽기를 기다리지 않고 방 상태를 고쳐요 / Update a room's state now."""
        device = self.devices.get(f"{BRAND_PREFIX}_{self._room_type}_{room}")
        if device is None or not isinstance(device.info.state, dict):
            return
        state = {
            k: v for k, v in device.info.state.items() if k not in DUTY_CYCLE_KEYS
        }
        state.update(self._duty_fields(room))
        state.update(fields)
        self.set_device(self._room_type, str(room), None, state)

    def _duty_cycle_changed(self, room: int, _state: Any) -> None:
        self._set_thermostat_fields(room)

    def restore_duty_cycle_state(
        self, room: int, preset: str, setpoint: float | None = None,
        heating: bool = False, pulse_at: datetime | None = None,
    ) -> bool:
        """HA 재시작 후 프리셋 복원 / Restore a room's preset after a restart.

        climate.py 가 RestoreEntity 로 읽은 마지막 상태로 불러요. 방별
        온도조절기(2.0)에서만 듀티 사이클이 있어요.
        Called by climate.py with the state RestoreEntity recovered. Only
        per-room (2.0) thermostats have a duty cycle.
        """
        if not self.duty_capable:
            return False
        return self.duty_cycle.restore_room(room, preset, setpoint, heating, pulse_at)

    async def _thermostat_command(self, room: int, kwargs: dict | None) -> bool:
        """프리셋과 듀티 사이클 방의 명령 / Presets, and commands for a
        duty-cycled room. True when handled here; False to send as usual."""
        kwargs = kwargs or {}
        preset = kwargs.get("preset_mode") or kwargs.get("preset")
        if preset is not None:
            profile = self.duty_cycle.set_preset(room, preset)
            if not profile.active:
                # 'none' 은 그 온도로 켜기만 해요. / 'none' just turns on at its temperature.
                await self._send_room(room, f"on/{profile.canonical_setpoint_c:g}")
            return True
        raw = kwargs.get("room")
        if not isinstance(raw, str) or "/" not in raw:
            return False
        parts = raw.split("/")
        active = self.duty_cycle.is_active_for(room)
        try:
            target = float(parts[1])
        except (IndexError, ValueError):
            return False
        if parts[0] == "off":
            if not self.duty_cycle.has_preset(room):
                return False
            if active:
                # 끄면 프리셋은 쉬어요. 켜면 다시 돌아요. 월패드 설정 온도는
                # 그대로 실어 보내요 (HA 목표를 쓰면 밸브용 설정 온도가 덮여요).
                # Turning a room off pauses its preset; turning it on resumes
                # it. The off carries the wall setpoint unchanged: writing the
                # HA target would overwrite the setpoint the valve relies on.
                temp = self.duty_cycle.command_temp(room, target)
                self.duty_cycle.turn_off(room, target)
                await self._send_room(room, f"off/{temp:g}")
            else:
                # 쉬는 중에는 목표만 기억해요. 월패드는 이미 꺼져 있어요.
                # While paused, only the target is remembered; the wall unit
                # is already off.
                self.duty_cycle.set_setpoint(room, target)
                self._set_thermostat_fields(room, **{SERVICE_SET_TEMPERATURE: target})
            return True
        self.duty_cycle.set_setpoint(room, target)
        if active or self.duty_cycle.resume(room, target):
            # 다음 주기 판단에 쓰여요. / The controller applies it on its next tick.
            self._set_thermostat_fields(
                room, **{ATTR_HVAC_MODE: HVACMode.HEAT, SERVICE_SET_TEMPERATURE: target}
            )
            return True
        return False

    async def _get_feature_list(self) -> Any:
        """기기 목록 응답 (2.0 모양) / The device list reply, 2.0-shaped.

        전송만 해요. 3.0 은 이것만 바꿔요 (unite3.py).
        Transport only; 3.0 replaces just this (unite3.py).
        """
        url = f"{self.entry.data[CONF_SESSION][CONF_URL]}/v2/api/features/apply"
        headers = {
            "Content-Type": "application/json",
            "User-Agent": V2_USER_AGENT,
            "access-token": self.entry.data[CONF_SESSION]["access-token"],
        }
        async with self.session.get(url=url, headers=headers) as response:
            return await reply_json(response)

    async def fetch_feature_list(self):
        """Fetch the list of available features."""
        
        # 이 목록이 없으면 기기가 하나도 안 생겨서 오류로 남겨요. 복구될
        # 때까지 한 번만이에요. / Without this list no device appears, so it
        # is an error; once until it recovers.
        try:
            resp = await self._get_feature_list()
        except Exception as ex:
            self._note_failure_once(
                "features", f"Could not read the device list: {why(ex)}", LOGGER.error
            )
            return
        if self.result_after_request(resp) != "ok" or not isinstance(
            resp.get("features"), list
        ):
            self._note_failure_once(
                "features", f"The server refused the device list: {str(resp)[:300]}",
                LOGGER.error,
            )
            return
        self._note_recovered_once("features", "Device list")
        LOGGER.debug(f"Fetched feature list: {resp}")
        self.features_list.extend(resp["features"])
        try:
            await self.process_features(resp["features"])
        except Exception:  # noqa: BLE001
            LOGGER.exception("Error reading the devices in the device list")
        self._schedule_list_recheck()

    def _short_kinds(self) -> set[str]:
        """목록에 0개로 나오지만 엔티티가 있는 기기 종류.
        Kinds the device list shows as 0 that already have entities here.

        엔티티가 있으면 예전에는 있었다는 뜻이에요. 처음부터 없는 종류는
        엔티티가 없어서 다시 읽지 않아요.
        Entities mean the kind worked before. A kind the home never had has
        no entities, so it causes no reads.
        """
        zero = {f.get("name") for f in self.features_list if f.get("quantity") == 0}
        if not zero:
            return set()
        prefix = f"{BRAND_PREFIX}_"
        known = set()
        registry = er.async_get(self.hass)
        for entry in er.async_entries_for_config_entry(registry, self.entry.entry_id):
            uid = entry.unique_id or ""
            if uid.startswith(prefix):
                known.add(uid[len(prefix):].split("-", 1)[0].split("_", 1)[0])
        return zero & known

    def _schedule_list_recheck(self) -> None:
        """빠진 종류가 있으면 목록을 다시 읽을 때를 잡아요.
        Schedule the next device list read while a known kind shows 0."""
        if self._list_recheck_unsub is not None:
            return
        short = self._short_kinds()
        if not short:
            self._list_rechecks = 0
            return
        if not self._list_rechecks:
            LOGGER.warning(
                "The device list shows 0 %s, which this home had before. Reading "
                "the list again in 5 and 15 minutes, then hourly until they return. "
                "If they were removed for good, delete their entities to stop this",
                ", ".join(sorted(short)),
            )
        delay = LIST_RECHECK_SECONDS[min(self._list_rechecks, len(LIST_RECHECK_SECONDS) - 1)]
        self._list_rechecks += 1

        @callback
        def _due(_now) -> None:
            self._list_recheck_unsub = None
            self.hass.async_create_task(self._recheck_list())

        self._list_recheck_unsub = async_call_later(self.hass, delay, _due)

    async def _recheck_list(self) -> None:
        """목록을 다시 읽고 돌아온 종류만 읽어요. 명령은 보내지 않아요.
        Read the list again and read only the kinds that returned. No commands."""
        resp = None
        if not self.holding():
            try:
                resp = await self._get_feature_list()
            except Exception as ex:  # noqa: BLE001
                LOGGER.debug(f"Device list re-read failed: {why(ex)}")
        if not (
            isinstance(resp, dict)
            and self.result_after_request(resp) == "ok"
            and isinstance(resp.get("features"), list)
        ):
            self._schedule_list_recheck()
            return
        fresh = {f.get("name"): f for f in resp["features"] if isinstance(f, dict)}
        back = [
            fresh[f["name"]] for f in self.features_list
            if f.get("quantity") == 0 and (fresh.get(f.get("name")) or {}).get("quantity")
        ]
        if back:
            names = {f["name"] for f in back}
            self.features_list = [
                fresh[f["name"]] if f.get("name") in names else f
                for f in self.features_list
            ]
            LOGGER.info(
                "The device list shows %s again; reading them now",
                ", ".join(sorted(names)),
            )
            # 난방은 다음 조회 때 방별 차례로 들어가요.
            # Heating joins at the next scan, with its per-room schedule.
            reads = [
                (f["name"], i)
                for f in back if f["name"] != "thermostat"
                for i in range(1, 2 if f["name"] == "livinglight" else f["quantity"] + 1)
            ]
            for index, (name, room_id) in enumerate(reads):
                if self.holding():
                    break
                if index:
                    await asyncio.sleep(READ_GAP_SECONDS)
                await self.fetch_feature_status(name, room_id)
        self._schedule_list_recheck()


class BestinCenterAPI(CenterAPIv2):
    """BestinCenterAPI for Smart Home 1.0/2.0 API."""

    def __init__(
        self, 
        hass: HomeAssistant,
        entry: ConfigEntry,
        entity_groups: dict[str, set[str]],
        hub_id: str,
        version: str,
        add_device_callback: Callable
    ) -> None:
        """Initialize API and create session."""
        super().__init__(hass, entry)
        self.hass = hass
        self.entry = entry
        self.entity_groups = entity_groups
        self.hub_id = hub_id
        self.version = version
        self.add_device_callback = add_device_callback
        self.platform_map = (
            CENTER_PLATFORM_MAP if version == SMART_HOME_1 else CENTER_V2_PLATFORM_MAP
        )

        connector = aiohttp.TCPConnector()
        self.session = aiohttp.ClientSession(
            connector=connector, trace_configs=[self._trace_config()]
        )
        
        self.tasks: list[asyncio.Task] = []
        self.devices: dict[str, DeviceProfile] = {}
        self.last_update_time: datetime = datetime.now()
        self.last_sess_refresh: datetime = datetime.now()

    def get_short_hash(self, id: str) -> str:
        """Generate a short hash from the given ID."""
        hash_object = hashlib.sha256(id.encode()).digest()
        return base64.urlsafe_b64encode(hash_object)[:8].decode("utf-8").upper()

    async def start(self):
        """Start the API operations."""
        version_suffix = self.version[11:12]  # Smart Home 1.0
    
        if version_suffix == "1":
            refresh_minutes = 15
        elif CONF_V2_ACCOUNT_ID in self.entry.data:
            # 토큰이 60분짜리라 만료 전에 받아요. / Tokens last 60 min; renew early.
            refresh_minutes = V2_ACCOUNT_REFRESH_MINUTES
        else:
            refresh_minutes = 60
        refresh_session_interval = timedelta(minutes=refresh_minutes)
        device_status_interval = timedelta(
            minutes=self.entry.options.get(
                CONF_SCAN_INTERVAL,
                DEFAULT_V2_SCAN_INTERVAL if version_suffix == "2" else DEFAULT_SCAN_INTERVAL,
            )
        )
    
        refresh_session = getattr(self, f"_v{version_suffix}_refresh_session")
        device_status = getattr(self, f"_v{version_suffix}_device_status")
        self._refresh_session_fn = refresh_session

        async def timed_refresh(now=None) -> None:
            # 멈춘 동안에는 건너뛰어요. 끝날 때 새로 받아요.
            # Skipped while paused; the token is renewed when the pause ends.
            if not self.holding():
                await refresh_session(now)
    
        await refresh_session()
        self.hass.create_task(device_status())

        self.tasks = [
            async_track_time_interval(self.hass, timed_refresh, refresh_session_interval),
            async_track_time_interval(self.hass, device_status, device_status_interval)
        ]
        if version_suffix == "1":
            self.tasks.append(async_track_time_interval(
                self.hass, self.read_duty_rooms,
                timedelta(seconds=THERMOSTAT_POLL_SECONDS),
            ))
            self._track_room_sensors()
            self.duty_cycle.start(self.hass)
        if version_suffix == "2":
            self.tasks += [
                async_track_time_interval(
                    self.hass, self.read_due_thermostats,
                    timedelta(seconds=THERMOSTAT_TICK_SECONDS),
                ),
                async_track_time_interval(
                    self.hass, self.read_due_frequent,
                    timedelta(seconds=THERMOSTAT_TICK_SECONDS),
                ),
                async_track_time_change(
                    self.hass, self.read_energy_on_the_hour,
                    minute=ENERGY_POLL_MINUTE, second=0,
                ),
                async_track_time_interval(
                    self.hass, self._check_outage,
                    timedelta(seconds=OUTAGE_CHECK_SECONDS),
                ),
            ]
            if self.car_poll == CAR_POLL_FAST:
                self.tasks.append(async_track_time_interval(
                    self.hass, self.read_cars_fast,
                    timedelta(seconds=CAR_FAST_POLL_SECONDS),
                ))
            self._track_room_sensors()
            self.duty_cycle.start(self.hass)

    async def stop(self):
        """Stop all running tasks and timers and close the HTTP session."""
        if self.tasks:
            for task in self.tasks:
                task()
            self.tasks = []
        for unsub in self._room_sensor_unsub.values():
            unsub()
        self._room_sensor_unsub = {}
        if self._hold_unsub is not None:
            self._hold_unsub()
            self._hold_unsub = None
        # 아무것도 보내지 않고 멈춰요. 펄스 중인 방은 월패드가 맡아요.
        # Stop without sending anything; a room mid-pulse is left to the wall unit.
        await self.duty_cycle.stop()
        for cancel in self.feature_status_retry.values():
            cancel()
        self.feature_status_retry.clear()
        if self._list_recheck_unsub is not None:
            self._list_recheck_unsub()
            self._list_recheck_unsub = None
        # 세션을 닫지 않으면 다시 불러올 때마다 'Unclosed client session' 이 쌓입니다.
        # Close the session, or every reload leaves one open ("Unclosed client session").
        if not self.session.closed:
            await self.session.close()

    @callback
    async def enqueue_command(self, device_id: str, value: Any, **kwargs: dict | None):
        """Enqueue a command for a device."""
        parts = device_id.split("_")
        device_type = parts[1]
        room_id = int(parts[2])
        # None 은 "기기 ID 에 위치 번호가 없음" 입니다. 0 은 실제 위치 번호라서
        # 방 번호로 바꾸면 안 됩니다. (pjb5592 님 포크에서 찾은 문제)
        # None means "the device ID has no position". 0 is a real position and
        # must not fall back to the room number. (Found in pjb5592's fork.)
        pos_id = None
        sub_type = None

        if len(parts) > 3:
            if parts[3].isdigit():
                pos_id = int(parts[3])
            else:
                sub_type = parts[3]
        if len(parts) > 4:
            pos_id = int(parts[4])
            sub_type = parts[3]
        # 1.0 방과 방별 온도조절기(2.0)는 iPark 앱 방식과 같은 듀티 사이클을 써요.
        # 1.0 rooms and per-room (2.0) thermostats use the iPark app route's
        # duty cycle.
        if (
            device_type == self._room_type
            and self.duty_capable
            and await self._thermostat_command(room_id, kwargs)
        ):
            return
        # 그 밖의 온도조절기: 프리셋은 그 온도를 보내기만 해요.
        # Other thermostats: a preset only sends its temperature.
        if kwargs and ("preset_mode" in kwargs or "preset" in kwargs):
            preset = kwargs.get("preset_mode") or kwargs.get("preset")
            value = preset_setpoint(preset)
            if value is None:
                LOGGER.warning("Unknown preset %r ignored", preset)
                return
            sub_type = SERVICE_SET_TEMPERATURE
            kwargs = None  # handled
        if kwargs:
            sub_type, value = next(iter(kwargs.items()))

        if self.version == SMART_HOME_1:
            if device_type == "doorlock":
                LOGGER.warning("For doorlock, command is not supported.")
            else:
                unit_id = f"{sub_type}{room_id if pos_id is None else pos_id}" \
                    if kwargs else f"{device_type}{'' if pos_id is None else pos_id}"
                await self.request_home_device(device_type, room_id, unit_id, value)
        else:
            if device_type == "lobby":
                if value == "on" or value is True:
                    await self.open_lobby_door(room_id)
            elif device_type == "doorlock":
                # 잠그기만 돼요. 엔티티가 열기를 막아요.
                # Lock only; the entity refuses unlocking.
                if kwargs.get("lock"):
                    await self.lock_doorlock(room_id)
            elif device_type == "mode":
                # 외출 설정만 돼요. 해제는 엔티티가 막아요.
                # Arm away only; the entity refuses disarming.
                if kwargs.get("arm") == "away":
                    await self.set_away_mode(room_id)
            elif device_type == "elevator":
                await self.elevator_call_request(
                    "up" if len(parts) > 3 and parts[3] == "up" else "down"
                )
            else:
                unit_id = (
                    f"{sub_type}{room_id if pos_id is None else pos_id}"
                    if kwargs else f"{device_type}1"
                )
                await self.request_feature_command(device_type, room_id, unit_id, value)

    def get_devices_from_domain(self, domain: str) -> list:
        """Get devices for a specific domain.

        플랫폼이 준비되기 전에 상태가 온 장치도 돌려줘요 (iparkapp.py 의
        v1.4.20 수정과 같아요). 예전에는 이미 엔티티가 된 장치만 돌려줘서,
        아이디 로그인처럼 시작이 빠르면 조명·도어락이 생기지 않았어요.
        Also returns devices whose status arrived before the platform was
        set up (the same fix iparkapp.py got in v1.4.20). This used to list
        only devices that already had an entity, so with a fast start (the
        ID login) the lights and doorlock never got entities.
        """
        return [
            device for device in self.devices.values() if device.domain == domain
        ]

    def initial_device(self, device_id: str, sub_id: str | None, state: Any) -> dict:
        """Initialize a device with given parameters."""
        device_type, device_room = device_id.split("_")
    
        did_suffix = f"_{sub_id}" if sub_id else ""
        device_id = f"{BRAND_PREFIX}_{device_id}{did_suffix}"
        # 표시명에는 식별자만 넣습니다. 친근한 유형 라벨은 device_info 레벨에서
        # 한 번만 붙으므로 여기서 또 넣으면 중복됩니다 (예: "Temper Temper 1").
        # Entity name carries only room / sub-id; the friendly type label is
        # added once at device_info level. Keeping it here too produced ugly
        # doubled names like "BESTIN Temper Temper 1".
        if device_type == "energy" and sub_id in ENERGY_FRIENDLY_LABELS:
            # iPark 앱 방식과 같은 이름이에요. / Named as on the iPark app route.
            device_name = ENERGY_FRIENDLY_LABELS[sub_id]
            if sub_id.startswith("avg_") and sub_id[4:] in V2_ENERGY_COMPLEX_AVG_KINDS:
                # 전기만 같은 평형 평균이고 나머지는 단지 전체 평균이에요.
                # Only electricity is the same-size average; the rest are
                # whole-complex averages.
                device_name = device_name.replace("neighbor avg", "complex avg")
        elif sub_id:
            sub_id_parts = sub_id.split("_")
            device_name = f"{device_room} {' '.join(sub_id_parts)}".strip()
        else:
            device_name = f"{device_room}"

        if sub_id and not sub_id.isdigit():
            device_type = f"{device_type}:{''.join(filter(str.isalpha, sub_id))}"
        
        if device_type not in MAIN_DEVICES:
            uid_suffix = f"-{self.get_short_hash(self.hub_id)}"
        else:
            uid_suffix = ""
        unique_id = f"{device_id}{uid_suffix}"

        if device_id not in self.devices:
            device_info = DeviceInfo(
                device_type=device_type,
                name=device_name,
                room=device_room,
                state=state,
                device_id=device_id,
            )
            self.devices[device_id] = DeviceProfile(
                enqueue_command=self.enqueue_command,
                domain=self.platform_map.get(
                    device_type, self.platform_map[device_type.split(":")[0]]
                ),
                unique_id=unique_id,
                info=device_info,
            )
        return self.devices[device_id]

    def set_device(
        self, device_type: str, device_number: int, unit_id: str | None, status: Any
    ):
        """Set device status and add it if not exists."""
        if device_type not in self.platform_map:
            LOGGER.error(f"Unsupported device type: {device_type}")
            return
        
        device_id = f"{device_type}_{device_number}"
        device = self.initial_device(device_id, unit_id, status)

        if unit_id and not unit_id.isdigit():
            format_device = f"{device_type}:{''.join(filter(str.isalpha, unit_id))}"
            # 'energy:mineelec' 같은 하위 유형은 기본 유형의 플랫폼을 따라요.
            # Sub-types such as 'energy:mineelec' use their base type's platform.
            device_platform = self.platform_map.get(
                format_device, self.platform_map[device_type]
            )
        else:
            device_platform = self.platform_map[device_type]
        
        device_uid = device.unique_id
        device_info = device.info
        if device_uid not in self.entity_groups.get(device_platform, []):
            signal = PLATFORM_SIGNAL_MAP[device_platform]
            before_add = device_info.state
            self.add_device_callback(signal, device)
            if device_info.state is not before_add:
                # 엔티티를 추가하면서 상태가 바뀌었어요 (재시작 전 프리셋 복원).
                # 그쪽이 더 새로우니 덮어쓰지 않아요.
                # Adding the entity changed the state (it restored the preset
                # from before the restart). That is newer, so keep it.
                return

        if device_info.state != status:
            device_info.state = status
            device.update_callbacks()

    def parse_xml_response(self, response: str) -> str:
        """Parse XML response and return result."""
        try:
            result = xmltodict.parse(response)
            return result["imap"]["service"]["@result"]
        except Exception as ex:
            LOGGER.error(f"XML parsing error: {ex}")
            return None

    def result_after_request(self, response: dict | str) -> str:
        """Process response after request based on API version."""
        if self.version == SMART_HOME_1:
            result_data = self.parse_xml_response(response)
        else:
            result_data = response.get("result", None)
        return result_data

    def _parse_common_status(
        self, device_type: str, device_number: int, unit_num: str, unit_status: dict | str
    ):
        """Parse common status for devices."""
        if isinstance(unit_status, dict):
            status_value = unit_status
        else:
            status_value = unit_status in ["on", "open"]
        self.set_device(device_type, device_number, unit_num, status_value)

    def _parse_electric_status(
        self, device_number: int, unit_num: str, unit_status: str
    ):
        """Parse electric device status."""
        status_parts = unit_status.split("/")
        for status_key in status_parts:
            is_set = status_key in ["set", "unset"]
            conv_unit_num = f"standbycut_{unit_num}" if is_set else unit_num
            status_value = status_key in ["set", "on"]
            if (
                # Version 1 has one standby power cut-off per room
                self.version == SMART_HOME_1 
                and conv_unit_num.startswith("standbycut_")
                and int(unit_num) > 1
            ):
                continue
            self.set_device("electric", device_number, conv_unit_num, status_value)

    def _parse_thermostat_status(
        self, device_number: int, unit_num: str, unit_status: str
    ):
        """Parse thermostat status."""
        status_parts = unit_status.split("/")
        if self.thermostat_division and not 5 <= float(status_parts[1]) <= 40:
            # 앱의 설정 범위(5~40도) 밖이면 방 온도조절기가 아니에요. 한 단지의
            # 6번 줄은 63/63 에 고정돼 있어요 (iparkapp.py 도 숨겨요).
            # A setpoint outside the app's 5-40 range is not a room
            # thermostat. One complex's sixth row is pinned at 63/63 (iparkapp.py
            # hides it too).
            LOGGER.debug(f"Ignoring thermostat row {unit_num}: {unit_status}")
            self.thermostat_ignored.add(str(unit_num))
            return
        current = float(status_parts[2])
        status_value = {
            ATTR_HVAC_MODE: HVACMode.HEAT if status_parts[0] == "on" else HVACMode.OFF,
            SERVICE_SET_TEMPERATURE: float(status_parts[1]),
            ATTR_CURRENT_TEMPERATURE: current,
        }
        self._room_status(
            "thermostat", unit_num, status_parts, status_value,
            bool(self.thermostat_division),
        )

    def _room_status(
        self, device_type: str, unit_num: str, status_parts: list[str],
        status_value: dict, duty_ok: bool,
    ) -> None:
        """방 온도조절기 읽기 마무리 / Finish a room thermostat read: presets,
        the room sensor and the duty cycle. 2.0 thermostat and 1.0 temper
        rows share it; ``duty_ok`` says whether this home duty cycles."""
        current = status_value[ATTR_CURRENT_TEMPERATURE]
        room = int(unit_num) if str(unit_num).isdigit() else None
        duty = duty_ok and room is not None
        # 듀티 사이클 방(1.0, 방별 2.0)은 듀티 사이클 프리셋, 그 밖에는 예전
        # 프리셋이고 그 온도를 보내기만 해요.
        # Duty-cycled rooms (1.0, per-room 2.0) get the duty-cycle presets;
        # others keep the old list, where a preset just sends its temperature.
        status_value["preset_modes"] = list(
            PRESET_MODES_DUTY if duty else PRESET_MODES_DEFAULT
        )
        if duty:
            # 제어기는 월패드 온도로 켜는 온도를 정해요 (월패드가 자기 센서로 판단해요).
            # 벽에서 바꾼 것도 여기서 알아차려요.
            # The controller sets its pulse from the wallpad's own reading,
            # and notices changes made at the wall from this read.
            self.duty_cycle.upsert_current_temp(room, current)
            self.duty_cycle.wall_report(
                room, status_parts[0] == "on", float(status_parts[1])
            )
        if room in self.room_sensors:
            # 고른 센서 값을 보여 주고 월패드 값은 속성으로 남겨요.
            # Show the mapped sensor; keep the wallpad's reading as an attribute.
            entity_id = self.room_sensors[room]
            existing = self.devices.get(f"{BRAND_PREFIX}_{device_type}_{unit_num}")
            previous = (
                existing.info.state.get(ATTR_CURRENT_TEMPERATURE)
                if existing is not None and isinstance(existing.info.state, dict)
                else None
            )
            self.duty_cycle.set_sensor_temp(
                room, *room_sensor_reading(self.hass.states.get(entity_id))
            )
            status_value["wallpad_temperature"] = current
            status_value["temperature_sensor"] = entity_id
            # 센서가 조용하면 제어기가 쓰는 추정값이 보여요.
            # With the sensor quiet, the controller's estimate shows.
            status_value[ATTR_CURRENT_TEMPERATURE] = room_temperature(
                self.hass, self.duty_cycle.room_temp(room), current, previous
            )
        if duty:
            status_value.update(self._duty_fields(room))
        self.set_device(device_type, unit_num, None, status_value)
        if duty and room in self.room_sensors and room not in self._seeded_rooms:
            self._seed_room(room, f"{BRAND_PREFIX}_{device_type}_{unit_num}")

    def _parse_temper_status(
        self, device_number: int, unit_num: str, unit_status: str
    ):
        """Parse temper(thermostat) status."""
        status_parts = unit_status.split("/")
        status_value = {
            ATTR_HVAC_MODE: HVACMode.HEAT if status_parts[0] == "on" else HVACMode.OFF,
            SERVICE_SET_TEMPERATURE: float(status_parts[1]),
            ATTR_CURRENT_TEMPERATURE: float(status_parts[2]),
        }
        # 1.0 방도 2.0 방별 온도조절기처럼 듀티 사이클을 해요.
        # 1.0 rooms duty cycle like per-room 2.0 thermostats.
        self._room_status(
            "temper", unit_num, status_parts, status_value,
            self.version == SMART_HOME_1,
        )
    
    def _parse_ventil_status(
        self, device_number: int, unit_num: str, unit_status: str
    ):
        """Parse ventilation status."""
        is_off = unit_status == "off"
        speed_list = [SPEED_STR_LOW, SPEED_STR_MEDIUM, SPEED_STR_HIGH]
        status_value = {
            ATTR_STATE: not is_off,
            WIND_SPEED: unit_status if not is_off else "off",
            "speed_list": speed_list,
            ATTR_PRESET_MODE: None,
        }
        self.set_device("ventil", device_number, None, status_value)

    async def _v1_device_status(self, args=None):
        """Update device status for v1 API."""
        if isinstance(args, datetime):
            self.last_update_time = args
        
        await asyncio.gather(
            *[self.fetch_device_status("light", i) for i in range(6)],
            *[self.fetch_device_status("electric", i) for i in range(1, 6)],
            *[self.fetch_device_status("temper", i) for i in range(1, 6)],
            self.fetch_device_status("gas"),
            self.fetch_device_status("ventil"),
            self.fetch_device_status("doorlock")
        )

    async def _v1_refresh_session(self, args=None):
        """Refresh session for v1 API."""
        url = f"http://{self.entry.data[CONF_IP_ADDRESS]}/webapp/data/getLoginWebApp.php"
        params = {
            "login_ide": self.entry.data[CONF_USERNAME],
            "login_pwd": self.entry.data[CONF_PASSWORD]
        }
        try:
            async with self.session.get(url=url, params=params, timeout=5) as response:
                resp = await response.json(content_type="text/html")
                if response.status != 200 or "_fair" in resp:
                    LOGGER.error(f"Session refresh failed: {resp.get('msg', 'Unknown error')}")
                    return

                cookies = response.cookies
                new_cookie = {
                    "PHPSESSID": cookies.get("PHPSESSID").value if cookies.get("PHPSESSID") else None,
                    "user_id": cookies.get("user_id").value if cookies.get("user_id") else None,
                    "user_name": cookies.get("user_name").value if cookies.get("user_name") else None,
                }
                LOGGER.debug(f"Session refreshed: {resp}, Cookie: {new_cookie}")
                if isinstance(args, datetime):
                    self.last_sess_refresh = args
                self.hass.config_entries.async_update_entry(
                    entry=self.entry,
                    data={**self.entry.data, CONF_SESSION: new_cookie},
                )
                await asyncio.sleep(1)
        except Exception as ex:
            LOGGER.error(f"Exception during session refresh: {type(ex).__name__}: {ex}")

    async def _v1_fetch_status(
        self, url: str, params: dict, device_type: str, device_number: int
    ):
        """Fetch status for v1 API devices."""
        cookies = self.entry.data[CONF_SESSION]
        name = f"{device_type} {device_number}"
        response_text = None
        try:
            async with self.session.get(url=url, cookies=cookies, params=params) as response:
                response.raise_for_status()
                response_text = await response.text()
                if not response_text.strip():
                    LOGGER.warning(f"Empty response for {name}")
                    self._note_v1_status(device_type, device_number, "empty")
                    return

                try:
                    root = ET.fromstring(response_text)
                except ET.ParseError as e:
                    LOGGER.error(f"XML parsing error for {name}: {e}")
                    self._note_v1_status(device_type, device_number, "bad xml", response_text)
                    return
                
                status_infos = root.findall(".//status_info")
                if not status_infos:
                    LOGGER.warning(f"No status info found for {name}")
                    self._note_v1_status(device_type, device_number, "no status", response_text)
                    return
                self._note_v1_status(device_type, device_number, "ok", rows=len(status_infos))
                unit_statuses = [
                    (info.attrib["unit_num"], info.attrib["unit_status"])
                    for info in status_infos
                ]
                for unit_num, unit_status in unit_statuses:
                    if device_type in ["light", "livinglight", "gas", "doorlock"]:
                        self._parse_common_status(device_type, device_number, unit_num[-1], unit_status)
                    if hasattr(self, name := f"_parse_{device_type}_status"):
                        getattr(self, name)(device_number, unit_num[-1], unit_status)
        except Exception as ex:
            LOGGER.error(f"Error getting status for {name}: {ex}")
            self._note_v1_status(device_type, device_number, type(ex).__name__, response_text)

    def _note_v1_status(
        self, device_type: str, device_number: int, result: str,
        body: str | None = None, rows: int = 0,
    ) -> None:
        """1.0 상태 조회 결과를 장치별로 남겨요 / Record a 1.0 status reply."""
        key = f"{device_type}:{device_number}"
        previous = self.v1_status.get(key, {})
        ok = result == "ok"
        self.v1_status[key] = {
            "result": result,
            "rows": rows,
            "at": datetime.now().isoformat(timespec="seconds"),
            "ever_ok": ok or previous.get("ever_ok", False),
            "fail_streak": 0 if ok else previous.get("fail_streak", 0) + 1,
        }
        if not ok and body:
            self.v1_bad_reply[key] = body[:400]
    
    async def fetch_device_status(self, device_type: str, device_number: int = 1):
        """Fetch status for a specific device type."""
        params = {
            "req_action": "status"
        }
        
        if device_type == "light":
            params["req_name"] = "remote_access_light" if device_number != 0 else "remote_access_livinglight"
            if device_number != 0:
                params["req_dev_num"] = device_number
        elif device_type == "electric":
            params["req_name"] = "remote_access_electric"
            params["req_dev_num"] = device_number
        elif device_type == "temper":
            params["req_name"] = "remote_access_temper"
            params["req_unit_num"] = f"room{device_number}"
        elif device_type == "gas":
            params["req_name"] = "remote_access_gas"
        elif device_type == "ventil":
            params["req_name"] = "remote_access_ventil"
        elif device_type == "doorlock":
            params["req_name"] = "remote_access_doorlock"
        
        url = f"http://{self.entry.data[CONF_IP_ADDRESS]}/mobilehome/data/getHomeDevice.php"
        await self._v1_fetch_status(url, params, device_type, device_number)
    
    async def request_home_device(
        self, device_type: str, room_id: int, unit: str, value: str,
        pulse: bool = False,
    ):
        """Request a home device.

        pulse 는 듀티 사이클이 보내는 켜기/끄기예요. debug 로만 남기고 바로
        다시 읽지 않아요 (제어기가 직접 읽어 확인해요).
        pulse marks a duty-cycle on/off: logged at debug only and not read
        back here (the controller reads the room back itself).
        """
        params = {
            "req_name": "remote_access_livinglight"
                if device_type == "light" and room_id == 0 else f"remote_access_{device_type}",
            "req_action": "control",
            "req_unit_num": unit,
            "req_ctrl_action": value,
        }
        if device_type not in ["gas", "ventil"]:
            params["req_dev_num"] = room_id

        url = f"http://{self.entry.data[CONF_IP_ADDRESS]}/mobilehome/data/getHomeDevice.php"
        cookies = self.entry.data[CONF_SESSION]
        try:
            async with self.session.get(url=url, cookies=cookies, params=params) as response:
                response.raise_for_status()
                resp = await response.text()
                result_status = self.result_after_request(resp)

                if response.status == 200 and result_status == "ok" and pulse:
                    LOGGER.debug(f"Duty cycle: {unit}={value}")
                elif response.status == 200 and result_status == "ok":
                    LOGGER.info(f"{device_type} in room {room_id} set to {unit}={value}.")
                    await self.fetch_device_status(device_type, room_id)
                else:
                    LOGGER.warning(
                        f"Failed to set {device_type} in room {room_id} to "
                        f"{unit}={value}. Response: {resp}"
                    )
        except Exception as ex:
            LOGGER.error(
                f"Error setting {device_type} in room {room_id} to {unit}={value}: "
                f"{type(ex).__name__}: {ex}"
            )
