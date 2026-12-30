"""온돌 듀티 사이클 제어기 — Pulse-and-rest controller for Korean ondol thermostats.

월패드의 이진 on/off 와 setpoint 만으로는 바닥난방의 큰 열관성에 비해 너무 거친
제어가 됩니다. 본 모듈은 길이가 고정된 펄스와 길이가 바뀌는 휴지(rest) 로
방을 데웁니다.

The wallpad's binary on/off + setpoint is too coarse for the high thermal mass
of a Korean radiant floor. This module heats a room with **fixed-length
pulses and variable rests**:

  - 밸브 열림 시간 고정 (방마다 설정) — each pulse holds the valve open
    for a fixed time, the room's valve open time, set on the thermostat
    device page. It should be no longer than one flush: the time
    the new water takes to push the old water out of the room loop. Past
    that, hot water leaves through the return and is billed by m³ without
    giving its heat. Shorter pulses work about as well (Tang 2018): the hot
    water left in the floor pipe keeps heating the slab during the rest.
  - 휴지 길이로 조절 — the rest varies with how far the room is below its
    target: rest = pulse × (100 / duty − 1), never shorter than the preset's
    minimum rest. Duty is proportional: (target − room) / band × 100.
  - 펄스는 끝까지, 그다음엔 꼭 휴지 — a pulse always runs its full length
    and is always followed by at least the preset's minimum rest, even far
    below target. Holding the valve open past one flush only sends hot water
    out the return, billed by m³, while short pulses with rests heat about
    as well.
  - 목표 도달 시 펄스 없음 — at or above target there is no pulse at all.
  - 끄면 쉬고, 켜면 다시 — turning a room off pauses its preset and turning
    it on resumes it. Only picking 'none' (Wall unit) forgets the preset.
  - 펄스 순서 (옵션) — with a pulse order set in the options, the listed
    rooms never pulse at the same time. When one of them is due, every
    listed room whose rest is at least half done joins a chain, and they
    pulse back to back in that order, so each pulse after the first opens
    onto a manifold full of hot water. List the smallest coil first: its
    short loop flushes the cooled manifold water fastest, and the longest
    coil gets the hottest water last. Once chained, rooms stay in step,
    because their rests are usually the same minimum rest. Rooms not listed
    keep their own timers, and a room that just picked a preset, was turned
    on or came back after a restart decides at once as before.
  - 벽 조절기는 리모컨 — under a preset the wall unit works as a remote: a
    temperature set there becomes the target, on resumes and off pauses. On
    away and frost a new temperature at the wall means someone is home, so
    the preset ends and the wall unit takes over.

근거 / Basis (``temp/research/ondol_duty_cycle_research.md`` errata box):
Tang et al. 2018 (short fixed on-time, variable off-time; on-time no longer
than one flush) and Danfoss US 9027847 (standing water keeps giving heat to
the floor for ~15-20 min). The bands and minimum rests below are still
starting guesses to tune against measurements.

게이트웨이 독립 — gateway-agnostic: callers inject a send-command callback,
so iparkapp and center use the same controller.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any, Awaitable, Callable

from .const import LOGGER


# ---------------------------------------------------------------------------
# preset_mode 이름 — preset_mode names.
# ---------------------------------------------------------------------------
# 듀티 사이클 방은 네 가지만 써요: 월패드 제어 (none), 듀티 사이클, 외출,
# 동파 방지. 목표 온도는 사용자가 정하니까 온도만 다른 프리셋은 필요 없어요.
# Duty-cycled rooms have four: Wall unit (none), Duty cycle, Away and Frost.
# The user sets the target, so presets that only differed by temperature
# are gone. Thermostats without a duty cycle keep the old list, where a
# preset just sends its temperature.

PRESET_NONE = "none"              # Wall unit: the wallpad's own thermostat
PRESET_DUTY_CYCLE = "duty_cycle"  # HA pulses on the room sensor to the target
PRESET_AWAY = "away"              # nobody home; a wall change ends it
PRESET_FROST = "frost"            # pipe protection; keeps guarding when off

# 예전 프리셋. 듀티 사이클이 없는 온도조절기에서는 그대로 쓰고, 듀티 사이클
# 방에서는 저장된 상태를 새 프리셋과 그 온도로 옮겨요.
# The old presets. Thermostats without a duty cycle still list them; on a
# duty-cycled room a saved one moves to the new preset at its temperature.
PRESET_COMFORT = "comfort"
PRESET_ECO = "eco"
PRESET_SLEEP = "sleep"
PRESET_VACATION = "vacation"
PRESET_BOOST = "boost"

LEGACY_PRESETS: dict[str, tuple[str, float]] = {
    PRESET_COMFORT: (PRESET_DUTY_CYCLE, 22.0),
    PRESET_ECO: (PRESET_DUTY_CYCLE, 20.0),
    PRESET_SLEEP: (PRESET_DUTY_CYCLE, 17.0),
    PRESET_BOOST: (PRESET_DUTY_CYCLE, 23.0),
    PRESET_VACATION: (PRESET_AWAY, 13.0),
}

PRESET_MODES_DUTY: tuple[str, ...] = (
    PRESET_NONE,
    PRESET_DUTY_CYCLE,
    PRESET_AWAY,
    PRESET_FROST,
)

# 듀티 사이클이 없는 온도조절기의 목록 (프리셋은 온도만 보내요).
# The list for thermostats without a duty cycle (a preset only sends its
# temperature).
PRESET_MODES_DEFAULT: tuple[str, ...] = (
    PRESET_NONE,
    PRESET_COMFORT,
    PRESET_ECO,
    PRESET_SLEEP,
    PRESET_AWAY,
    PRESET_VACATION,
    PRESET_FROST,
    PRESET_BOOST,
)


@dataclass(frozen=True)
class PresetProfile:
    """프리셋별 목표 온도와 제어값 — Profile for one preset.

    ``active`` 가 False 이면 ('none') 듀티 사이클을 하지 않고 월패드 자체
    로직에 맡깁니다. ``active`` False ('none') means no duty cycling: the
    wallpad's own thermostat runs the room.
    """

    name: str
    canonical_setpoint_c: float    # the setpoint this preset maps to
    active: bool                    # False = passthrough to the wallpad
    proportional_band_c: float = 0.0
    min_rest_s: int = 0             # shortest rest between pulses


# 프리셋 → 프로파일. 비례대와 최소 휴지는 출발값이라 실측으로 조정해야 해요.
# Profiles. The bands and minimum rests are starting guesses to tune against
# measurements (Danfoss: standing water gives heat for ~15-20 min).
PRESET_PROFILES: dict[str, PresetProfile] = {
    PRESET_NONE: PresetProfile(
        name=PRESET_NONE, canonical_setpoint_c=22.0, active=False,
    ),
    PRESET_DUTY_CYCLE: PresetProfile(
        name=PRESET_DUTY_CYCLE, canonical_setpoint_c=22.0, active=True,
        proportional_band_c=2.0, min_rest_s=15 * 60,
    ),
    PRESET_AWAY: PresetProfile(
        name=PRESET_AWAY, canonical_setpoint_c=16.0, active=True,
        proportional_band_c=3.0, min_rest_s=20 * 60,
    ),
    PRESET_FROST: PresetProfile(
        name=PRESET_FROST, canonical_setpoint_c=9.0, active=True,
        proportional_band_c=5.0, min_rest_s=30 * 60,
    ),
}


def preset_setpoint(preset: str) -> float | None:
    """프리셋의 온도 / A preset's temperature, old names included.

    듀티 사이클이 없는 온도조절기는 프리셋을 고르면 이 온도를 보내요.
    Thermostats without a duty cycle send this when a preset is picked.
    """
    if preset in PRESET_PROFILES:
        return PRESET_PROFILES[preset].canonical_setpoint_c
    if preset in LEGACY_PRESETS:
        return LEGACY_PRESETS[preset][1]
    return None

# 펄스는 켜기/끄기만 보내요. 온도는 월패드에 이미 있는 설정 온도를 그대로
# 실어 보내서 바뀌지 않아요. 밸브는 그 설정 온도가 월패드 온도보다 높아야
# 열려요. HA 가 펄스 중에 멈추면 월패드가 그 설정 온도까지 데워요.
# Pulses send only on and off. The temperature in the command is the
# setpoint already on the wall unit, so it never changes. The valve opens only
# while that setpoint is above the wallpad's own reading; if HA stops
# mid-pulse, the wall unit heats up to that setpoint.


# 프리셋 목표는 0.5 도 단위로 골라요. 반올림은 월패드가 해요.
# Preset targets take 0.5 degree steps; the wallpad does its own rounding.
TARGET_STEP_C = 0.5

# 벽에서 온도를 바꾸면 프리셋이 끝나는 프리셋 (집에 사람이 왔다는 뜻).
# Presets that end when someone changes the temperature at the wall: it
# means someone is home.
WALL_ENDS_PRESET = frozenset({PRESET_AWAY, PRESET_FROST})

# 끄는 명령은 이만큼 뒤에 방을 한 번 읽어 확인해요 (서버는 적용하지 않고도
# ok 라고 해요). 켜는 명령은 읽지 않아요: 빠진 펄스는 다음 펄스가 메워요.
# An off is checked with one read this long after it (the server says ok
# even when it doesn't apply a command). An on is not read back: a missed
# pulse is made up by the next one.
CHECK_DELAY_S = 60

# 안 먹은 명령은 이만큼만 다시 보내요. 서버가 쓰기를 무시하는 동안 요청이
# 불어나지 않게요.
# A command that did not take is sent again only this many times, so calls
# don't multiply while the server ignores writes.
RESEND_LIMIT = 1

# 보낸 지 이만큼 안 된 명령은 읽기가 예전 상태를 보여도 아직 안 먹은 걸로
# 보지 않아요.
# A read this soon after a command that still shows the old state isn't
# taken as the command failing yet.
CHECK_MIN_S = 30

# 보내기에 실패하면 이만큼씩 늘려 가며 기다렸다 다시 보내요 (초).
# After a failed send, wait this long before trying again, growing each time
# (seconds).
SEND_RETRY_S = (60, 120, 300)

# 확인 읽기를 기다리는 시간 / How long to wait for the check read.
REFRESH_TIMEOUT_S = 20

# 기본 밸브 열림 시간 (분). 여러 방이 함께 열릴 때 배관 물이 한 번 바뀌는
# 시간보다 조금 짧아요.
# Default valve open time in minutes, just under one loop flush when rooms
# overlap. Calculated, not measured: with the figures published for one
# district-heated flat (KJACR 26(12) 2014: 10.2 L/min, 39-97 m loops of 16 mm
# pipe), one loop alone flushes in 1-2 min and all loops together in about 6.
DEFAULT_PULSE_MIN = 5
PULSE_MIN_RANGE = (2, 30)


TICK_INTERVAL_S = 30

# 방 센서가 끊겼을 때 / When the room sensor drops out.
# 지그비 센서는 가끔 몇 시간씩 조용해지는데, 상태는 마지막 값 그대로 남아요.
# 그래서 마지막 보고 시각으로 판단해요. 한 시간까지는 마지막 값을 그대로 쓰고,
# 그 뒤로는 월패드 추정값을 점점 더 많이 섞어요. 추정값의 비중은 (한 시간이
# 지난 뒤 흐른 시간) / (그 시간 + 2시간)이라서, 3시간째에 절반, 8시간째에 약
# 4분의 3이고, 12시간이 지나면 추정값만 써요. 월패드 추정값은 월패드 30분
# 평균에서, 센서가 살아 있던 지난 24시간 동안 월패드가 센서보다 높게 읽은
# 만큼을 뺀 값이에요. 3주치 기록으로 끊김 상황을 흉내 내 보니, 마지막 값은
# 시간이 갈수록 더 틀리고, 추정값은 월패드가 정수로 읽히는 탓에 늘 0.3 °C
# 안팎으로 틀렸어요. 둘을 이렇게 섞으니 3시간 만에 추정값으로 다 넘어가던
# 예전 방식보다 평균 오차가 줄었어요(0.27에서 0.25 °C, 난방 중인 사무실의
# 3시간 지점은 0.31에서 0.22 °C). 월패드 값을 그대로 쓰면 1.5~2 °C 높아서
# 난방이 멈춰요.
# Zigbee sensors sometimes go quiet for hours while their state keeps the
# last value, so the last report time decides. The last value holds for an
# hour, then the wallpad estimate's share grows as x / (x + 2 h), x being the
# time past the hold: half at 3 h, about three quarters at 8 h, and the
# estimate alone after 12 h. The estimate is the wallpad's 30 min mean minus
# how much higher it read than the sensor over the last 24 h while the
# sensor was live. Replaying three weeks of history with simulated dropouts,
# the held value drifts further the longer it is held, while the estimate is
# off by about 0.3 °C at any age because the wallpad reads whole degrees.
# This blend beat moving fully to the estimate by 3 h: mean error 0.27 to
# 0.25 °C, and for the heated office at 3 h, 0.31 to 0.22 °C. The raw
# wallpad reads 1.5-2 °C high, which stops the heating.
SENSOR_HOLD_S = 60 * 60
SENSOR_BLEND_S = 2 * 60 * 60
SENSOR_GIVE_UP_S = 12 * 60 * 60
# 이만큼 안에 보고한 센서로만 차이를 배워요. 사무실 센서는 99%가 35분 안에 보고해요.
# Only learn the difference from a sensor that reported this recently. The
# office sensor reports within 35 min 99% of the time.
SENSOR_FRESH_S = 40 * 60
WALL_MEAN_S = 30 * 60
OFFSET_WINDOW_S = 24 * 60 * 60
OFFSET_SAMPLE_S = 10 * 60
# 한 시간치 표본이 모여야 추정값을 써요 / An hour of samples before the
# estimate is used.
OFFSET_MIN_SAMPLES = 6
# 센서마다 보고 간격이 달라요(바뀔 때만 보고하거나 한 시간마다 보고하는 센서도
# 있어요). 평소 간격(보고 간격의 75 백분위)을 배워서, 살아 있다고 보는 시간은
# 그 두 배, 그대로 두는 시간은 세 배까지 늘려요. 위 값보다 짧아지지는 않아요.
# 끊긴 동안의 긴 간격은 75 백분위에 거의 영향을 주지 않아요.
# Sensors report at different rates: some only on change, some hourly. The
# usual gap (75th percentile of report gaps) is learned; the fresh window
# stretches to twice it and the hold to three times it, never below the
# values above. Long gaps from dropouts barely move the 75th percentile.
CADENCE_MIN_GAPS = 6
CADENCE_KEEP = 64
CADENCE_MAX_S = 2 * 60 * 60

# 야간 setback 기본값: 끔, 00:00~05:00, 시간당 펄스 1번까지. 기기 페이지에서
# 바꿔요. 낮에 온도를 유지하려면 시간당 2번쯤 필요해요.
# Night setback defaults: off, 00:00 to 05:00, at most one pulse an hour. Set
# on the device page. Holding a room steady by day takes about two an hour.
SETBACK_DEFAULT_START = time(0, 0)
SETBACK_DEFAULT_END = time(5, 0)
SETBACK_DEFAULT_PULSES = 1.0
SETBACK_PULSES_RANGE = (0.5, 4.0)


@dataclass
class NightSetback:
    """야간 setback / Night setback for every duty-cycle room.

    켜져 있으면 시작부터 끝 시각까지 듀티 사이클 프리셋 방의 펄스를 시간당
    pulses_per_hour 번까지로 줄여요. 목표 온도는 그대로라서, 목표보다 따뜻한
    방은 낮처럼 펄스하지 않아요. 시작이 끝보다 늦으면 자정을 넘겨요. 둘이
    같으면 꺼진 것과 같아요.
    While on, rooms on the Duty cycle preset pulse at most pulses_per_hour
    times an hour from start to end. The target stays as it is, so a room
    above it gets no pulse, as by day. A start later than the end runs past
    midnight; equal times never apply.
    """

    enabled: bool = False
    start: time = SETBACK_DEFAULT_START
    end: time = SETBACK_DEFAULT_END
    pulses_per_hour: float = SETBACK_DEFAULT_PULSES

    def active(self, now: datetime) -> bool:
        if not self.enabled or self.start == self.end:
            return False
        t = now.time()
        if self.start < self.end:
            return self.start <= t < self.end
        return t >= self.start or t < self.end

    def min_rest_s(self, pulse_s: float) -> float:
        """펄스 시작 간격이 한 시간 / 횟수가 되는 휴지 / The rest that spaces
        pulse starts an hour / pulses_per_hour apart."""
        return 3600.0 / self.pulses_per_hour - pulse_s

    @staticmethod
    def parse_time(value: Any, default: time) -> time:
        """옵션의 "HH:MM[:SS]" → time / An options string to a time."""
        if isinstance(value, time):
            return value
        try:
            return time.fromisoformat(str(value))
        except (TypeError, ValueError):
            return default

    @staticmethod
    def clamp_pulses(value: Any) -> float:
        try:
            pulses = float(value)
        except (TypeError, ValueError):
            return SETBACK_DEFAULT_PULSES
        lo, hi = SETBACK_PULSES_RANGE
        return min(max(pulses, lo), hi)


# 바닥 유지 펄스 기본값: 끔 (0분), 목표보다 1도 넘게 따뜻하면 멈춰요.
# Slab upkeep defaults: off (0 min); stops once a room is more than 1 C
# above its target.
UPKEEP_MIN_RANGE = (0.0, 240.0)
UPKEEP_DEFAULT_CEILING_C = 1.0
UPKEEP_CEILING_RANGE = (0.0, 3.0)


@dataclass
class SlabUpkeep:
    """바닥 유지 펄스 / Slab upkeep pulses for every duty-cycle room.

    바닥은 공기보다 세 시간쯤 늦게 반응해요. 사람, 컴퓨터, 히터 덕에 공기가
    목표보다 따뜻하면 펄스가 멈추고 그동안 바닥이 식어서, 열원이 사라지면
    방이 빠르게 식어요. 켜져 있으면 (분 > 0) 듀티 사이클 프리셋 방은 목표보다
    따뜻해도 적어도 이 간격마다 한 번 펄스해요. 목표보다 ceiling_c 넘게
    따뜻하면 멈춰요.
    The slab answers about three hours after the air. When people, a
    computer or a heater keep the air above target, pulses stop and the slab
    cools meanwhile, so the room drops fast once that heat goes. While on
    (minutes > 0), rooms on the Duty cycle preset pulse at least once every
    this many minutes, even above target. A room more than ceiling_c above
    its target gets none.
    """

    minutes: float = 0.0
    ceiling_c: float = UPKEEP_DEFAULT_CEILING_C

    @property
    def enabled(self) -> bool:
        return self.minutes > 0

    @staticmethod
    def _clamp(value: Any, rng: tuple[float, float], default: float) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return default
        return min(max(number, rng[0]), rng[1])

    @classmethod
    def clamp_minutes(cls, value: Any) -> float:
        return cls._clamp(value, UPKEEP_MIN_RANGE, 0.0)

    @classmethod
    def clamp_ceiling(cls, value: Any) -> float:
        return cls._clamp(value, UPKEEP_CEILING_RANGE, UPKEEP_DEFAULT_CEILING_C)


# 방별 야간 펄스: 없으면 집 전체 값을 따르고, 0 이면 그 방은 야간 한도가
# 없어요. Per-room night pulses: absent follows the house value; 0 exempts
# the room from the night cap.
NIGHT_ROOM_EXEMPT = 0.0


def clamp_room_night(value: Any) -> float | None:
    """옵션의 방별 야간 펄스 → None (집 값), 0 (한도 없음) 또는 횟수 /
    A saved per-room night value to None (house value), 0 (exempt) or a
    pulse count within range."""
    if value in (None, "", "house"):
        return None
    if value == "off":
        return NIGHT_ROOM_EXEMPT
    try:
        pulses = float(value)
    except (TypeError, ValueError):
        return None
    if pulses <= 0:
        return NIGHT_ROOM_EXEMPT
    lo, hi = SETBACK_PULSES_RANGE
    return min(max(pulses, lo), hi)


# 정상 상태 보정. 비례 제어만으로는 방이 목표보다 조금 낮게 머물러요 (열 손실을
# 메울 만큼의 듀티는 오차가 있어야 나와요). 오차를 아주 천천히 쌓아 목표에
# 더해요. 목표 근처에서만, 듀티 사이클 프리셋에서만, 야간 한도·부스트 중에는
# 쌓지 않아요.
# Steady-state trim. Proportional control alone leaves a room a little under
# target: the duty that covers the heat loss only comes with some error. The
# error is summed very slowly and added to the target. Only near target, only
# on the Duty cycle preset, and not while the night cap or a boost runs.
TRIM_TAU_S = 8 * 60 * 60   # 0.2 C under for 8 h -> 0.2 C of trim
TRIM_MAX_C = 0.5
TRIM_GATE_C = 0.75         # farther off than this (airing, warm-up): hold
TRIM_MAX_STEP_S = 2 * 60   # a long gap (restart, idle) counts as this much

# 부스트: 정한 시간 동안 최대 속도로 (펄스, 최소 휴지) 데우고 원래대로 돌아가요.
# 야간 한도와 무관하고, 목표보다 BOOST_CEILING_C 넘게 따뜻하면 쉬어요.
# Boost: heat at the fastest rate (a pulse, then the minimum rest) for a set
# time, then carry on as before. It ignores the night cap and holds off once
# the room is more than BOOST_CEILING_C above target.
BOOST_DEFAULT_MIN = 60.0
BOOST_MIN_RANGE = (10.0, 240.0)
BOOST_CEILING_C = 1.0


# 듀티 사이클 프리셋의 최소 휴지 (분). 외출과 동파 방지는 프로파일 값을 써요.
# Minimum rest for the Duty cycle preset, in minutes. Away and Frost keep
# their profile's own.
MIN_REST_DEFAULT_MIN = PRESET_PROFILES[PRESET_DUTY_CYCLE].min_rest_s / 60
MIN_REST_RANGE = (5.0, 60.0)


def clamp_min_rest_minutes(value: Any) -> float:
    try:
        minutes = float(value)
    except (TypeError, ValueError):
        return MIN_REST_DEFAULT_MIN
    return min(max(minutes, MIN_REST_RANGE[0]), MIN_REST_RANGE[1])


def clamp_boost_minutes(value: Any) -> float:
    try:
        minutes = float(value)
    except (TypeError, ValueError):
        return BOOST_DEFAULT_MIN
    return min(max(minutes, BOOST_MIN_RANGE[0]), BOOST_MIN_RANGE[1])


# ---------------------------------------------------------------------------
# 객실별 상태 — Per-room state
# ---------------------------------------------------------------------------

@dataclass
class RoomDutyCycleState:
    """객실 듀티 사이클 상태 — Per-room state (keyed by room number)."""

    room: int
    preset: str = PRESET_NONE
    user_setpoint: float = 22.0
    # 월패드가 보고한 온도. 아직 폴링 전이면 None. 밸브는 월패드 설정 온도가
    # 이 값보다 높아야 열려요 (월패드는 자기 센서로 판단해요).
    # The wallpad's own reading, None until the first poll. The valve opens
    # only while the wall setpoint is above it, because the wallpad decides
    # with its own sensor.
    current_temp: float | None = None
    # 기기 페이지에서 고른 방 센서의 마지막 값과 그 보고 시각. 센서가
    # unavailable 이 돼도 마지막 값은 남겨요. 센서가 없으면 None.
    # The mapped room sensor's last value and when it last reported. The
    # value is kept when the sensor goes unavailable. None with no sensor.
    sensor_temp: float | None = None
    sensor_at: datetime | None = None
    # unavailable 이었다가 돌아온 값을 기다리는 중인지와, 그때 똑같은 값이 온
    # 시각. 똑같은 값은 저장돼 있던 옛 값일 수 있어서 다음 보고까지 안 믿어요.
    # Whether the sensor went unavailable since its last report, and when an
    # identical value then came back. That may be a cached old value, so it
    # is not trusted until the next report.
    sensor_lost: bool = False
    sensor_echo_at: datetime | None = None
    # 월패드 읽기 (시각, 값) 30분치와, 월패드가 센서보다 높게 읽은 차이 24시간치.
    # Wallpad readings (time, value) for 30 min, and 24 h of how much higher
    # the wallpad read than the sensor.
    wall_samples: list[tuple[datetime, float]] = field(default_factory=list)
    offset_samples: list[tuple[datetime, float]] = field(default_factory=list)
    on_estimate: bool = False
    # 센서 보고 사이 간격(초), 최근 것부터 CADENCE_KEEP 개.
    # Seconds between sensor reports, the latest CADENCE_KEEP.
    report_gaps: list[float] = field(default_factory=list)
    # 꺼서 쉬는 중인 프리셋. 켜면 다시 돌아요.
    # A preset paused by turning the room off; turning it on resumes it.
    paused: bool = False
    # 마지막으로 보낸 (켜짐, 온도), 보낸 시각, 마지막 읽기. 벽에서 바꾼 것을
    # 알아차리는 데 써요.
    # The last (on, temperature) sent, when, and the latest report: used to
    # notice changes made at the wall.
    sent: tuple[bool, float] | None = None
    sent_at: datetime | None = None
    last_report: tuple[bool, float] | None = None
    # 보낸 명령이 안 먹었어요: 다음 tick 에 다시 보내요. 이 명령을 다시 보낸 수.
    # The last command did not take: send it again on the next tick. How many
    # times this command has been sent again.
    resend: bool = False
    resends: int = 0
    # 끈 뒤 확인 읽기를 할 시각 / When to read the room to check an off.
    check_at: datetime | None = None
    # 보내기에 실패한 횟수와 다시 보낼 수 있는 시각.
    # Failed sends in a row, and when sending may be tried again.
    send_fails: int = 0
    retry_at: datetime | None = None
    # 월패드 설정 온도가 너무 낮다고 이미 알렸나.
    # Already warned that the wall setpoint is too low to open the valve.
    wall_low: bool = False
    # 다시 읽어서 월패드가 보낸 명령대로인 걸 봤어요. 그 뒤로 다르면 사람이에요.
    # A read showed the wallpad matching the last command; any difference
    # after that is a person.
    confirmed: bool = False
    target_duty_pct: float = 0.0
    last_sent_phase: bool | None = None  # True = on, False = off, None = never
    phase_started_at: datetime = field(default_factory=datetime.now)
    # 마지막 펄스가 열린 시각이에요. 재시작한 뒤에도 휴지를 이어서 계산하려고
    # 저장해 둬요.
    # When the last pulse opened; saved so a restart carries on the rest.
    pulse_at: datetime | None = None
    # 정상 상태 보정 (°C, 목표에 더해요)과 마지막으로 쌓은 시각. 저장해요.
    # Steady-state trim (C, added to the target) and when it was last
    # summed. Saved across restarts.
    trim_c: float = 0.0
    trim_at: datetime | None = None
    # 부스트가 끝나는 시각, 부스트가 아니면 None. 저장해요.
    # When a boost ends, None when not boosting. Saved across restarts.
    boost_until: datetime | None = None

    @property
    def control_temp(self) -> float | None:
        """제어에 쓰는 온도: The temperature the controller acts on.

        iPark 웹앱 경로에서는 월패드 온도가 정수로 내림되어 오고 (월패드 자체는
        0.5 단위), 월패드 센서는 실제보다 높게 읽는 경우가 많으므로, 매핑된
        실내 센서가 살아 있으면 그 값을 우선합니다.
        Over the iPark web app the wallpad value arrives rounded down to whole
        degrees (the wall unit itself shows halves), and the wall unit often
        reads high, so a mapped room sensor takes priority. When it has gone
        quiet, see SENSOR_HOLD_S.
        """
        return self.temp_at(datetime.now())

    @property
    def wall_setpoint(self) -> float | None:
        """월패드에 있는 설정 온도, 아직 못 읽었으면 None / The setpoint on
        the wall unit, None until the first read. Pulses carry it unchanged."""
        return self.last_report[1] if self.last_report is not None else None

    def wall_mean(self, now: datetime) -> float | None:
        """월패드 30분 시간 가중 평균 / The wallpad's time-weighted 30 min mean.

        월패드는 정수로 읽혀서 경계에서 23과 24를 오가요. 평균을 내면
        그 비율에서 소수점 아래가 살아나요.
        The wallpad reads whole degrees and flips between 23 and 24 at a
        boundary; the mean recovers the fraction from how long each lasts.
        """
        return time_weighted_mean(self.wall_samples, now - timedelta(seconds=WALL_MEAN_S), now)

    def wall_offset(self) -> float | None:
        """월패드가 센서보다 높게 읽는 정도 / How much higher the wallpad reads."""
        if len(self.offset_samples) < OFFSET_MIN_SAMPLES:
            return None
        return sum(v for _, v in self.offset_samples) / len(self.offset_samples)

    def estimate(self, now: datetime) -> float | None:
        """센서 없이 추정한 방 온도 / The room temperature without the sensor."""
        offset = self.wall_offset()
        mean = self.wall_mean(now)
        if offset is None or mean is None:
            return None
        return round(mean - offset, 2)

    def report_cadence(self) -> float | None:
        """센서의 평소 보고 간격(초) / The sensor's usual report gap in
        seconds, None until enough gaps are seen."""
        if len(self.report_gaps) < CADENCE_MIN_GAPS:
            return None
        gaps = sorted(self.report_gaps)
        return min(gaps[int(len(gaps) * 0.75)], CADENCE_MAX_S)

    def note_report(self, at: datetime) -> None:
        """새 보고의 간격을 기록 / Record the gap to a new report."""
        if self.sensor_at is not None and at > self.sensor_at:
            self.report_gaps.append((at - self.sensor_at).total_seconds())
            del self.report_gaps[:-CADENCE_KEEP]

    def fresh_s(self) -> float:
        cadence = self.report_cadence()
        return max(SENSOR_FRESH_S, 2 * cadence) if cadence else SENSOR_FRESH_S

    def hold_s(self) -> float:
        cadence = self.report_cadence()
        return max(SENSOR_HOLD_S, 3 * cadence) if cadence else SENSOR_HOLD_S

    def sensor_weight(self, now: datetime) -> float:
        """추정값 쪽 무게, 0 = 센서만 / The estimate's weight, 0 = sensor only."""
        if self.sensor_at is None:
            return 0.0
        age = (now - self.sensor_at).total_seconds()
        if age >= SENSOR_GIVE_UP_S:
            return 1.0
        past = max(age - self.hold_s(), 0.0)
        return past / (past + SENSOR_BLEND_S)

    def uses_estimate(self, now: datetime) -> bool:
        """센서 값만으로 제어하는 게 아닌지 / Whether control leans on the
        wallpad estimate. False for a room with no sensor, which runs on the
        wallpad by design."""
        if self.sensor_temp is None:
            return self.wall_offset() is not None
        return self.sensor_weight(now) > 0

    def temp_at(self, now: datetime) -> float | None:
        if self.sensor_temp is None:
            # 센서 값이 한 번도 없으면 추정값, 그것도 없으면 월패드.
            # No sensor value at all: the estimate, else the wallpad.
            est = self.estimate(now)
            return est if est is not None else self.current_temp
        weight = self.sensor_weight(now)
        if weight == 0.0:
            return self.sensor_temp
        est = self.estimate(now)
        if est is None:
            # 아직 차이를 못 배웠으면 월패드 값 쪽으로 가요. 월패드는 높게 읽어서
            # 방이 더워지기보다 덜 데워지는 쪽으로 틀려요. 마지막 값을 계속
            # 두면 죽은 센서가 차가운 값에 멈춘 채 끝없이 난방할 수 있어요.
            # Nothing learned yet: move toward the wallpad itself. It reads
            # high, so the room errs cool rather than warm; holding forever
            # could heat without end on a dead sensor stuck at a cold value.
            est = self.wall_mean(now)
            if est is None:
                est = self.current_temp
            if est is None:
                return self.sensor_temp
        return round((1 - weight) * self.sensor_temp + weight * est, 2)

    def learn(self, now: datetime) -> None:
        """센서가 살아 있으면 월패드와의 차이를 10분마다 기록 / While the
        sensor is live, record the wallpad difference every 10 min."""
        if self.sensor_temp is None or self.sensor_at is None:
            return
        if (now - self.sensor_at).total_seconds() > self.fresh_s():
            return
        if self.offset_samples and (
            now - self.offset_samples[-1][0]
        ).total_seconds() < OFFSET_SAMPLE_S:
            return
        mean = self.wall_mean(now)
        if mean is None:
            return
        self.offset_samples.append((now, round(mean - self.sensor_temp, 3)))
        cutoff = now - timedelta(seconds=OFFSET_WINDOW_S)
        while self.offset_samples and self.offset_samples[0][0] < cutoff:
            self.offset_samples.pop(0)


def drop_echoes(
    rows: list[tuple[datetime, float | None]],
) -> list[tuple[datetime, float | None]]:
    """끊겼다가 똑같이 돌아온 값을 None 으로 / Blank values that came back
    identical after unavailable, until the value changes: they may be cached.
    Recorded rows are changes only, so a second report cannot be seen here."""
    out: list[tuple[datetime, float | None]] = []
    value: float | None = None
    lost = False
    for at, v in rows:
        if v is None:
            lost = True
        elif lost and v == value:
            v = None
        else:
            value, lost = v, False
        out.append((at, v))
    return out


def time_weighted_mean(
    samples: list[tuple[datetime, float]], start: datetime, end: datetime
) -> float | None:
    """계단식 값의 [start, end] 시간 가중 평균 / Time-weighted mean of a step
    series over [start, end]. The value before ``start`` counts from
    ``start``; with nothing before ``end``, None."""
    total = acc = 0.0
    for i, (t, v) in enumerate(samples):
        nxt = samples[i + 1][0] if i + 1 < len(samples) else end
        a, b = max(t, start), min(nxt, end)
        if b > a:
            secs = (b - a).total_seconds()
            total += secs
            acc += v * secs
    if total:
        return acc / total
    before = [v for t, v in samples if t <= end]
    return before[-1] if before else None


# Type alias for the gateway-supplied send callback.
# 콜백은 (room, ctrl_action_string) 을 받아 월패드에 비동기로 송신합니다.
# Signature: (room: int, ctrl_action: str) -> awaitable; ctrl_action is e.g.
# "on/27" or "off/22" — the same string the wallpad's req_ctrl_action expects.
SendCommand = Callable[[int, str], Awaitable[None]]


class DutyCycleController:
    """객실별 펄스·휴지 컨트롤러 — Per-room pulse-and-rest controller.

    한 인스턴스가 모든 객실을 관리하며 객실마다 별개의 프리셋을 가질 수 있습니다.
    밸브 열림 시간은 방마다 정하고, 없으면 기본값이에요. 게이트웨이별 송신 로직은
    ``send_command`` 콜백에 주입됩니다.

    A single instance manages all rooms; each room can be on its own preset.
    Each room has its own valve open time, else the default.
    Gateway-specific
    send logic is injected via the ``send_command`` callback.
    """

    def __init__(
        self,
        send_command: SendCommand,
        on_state_change: Callable[[int, RoomDutyCycleState], None] | None = None,
        pulse_min: float | None = None,
        refresh: Callable[[int], Awaitable[None]] | None = None,
        pulse_order: Any = None,
        room_pulse_min: dict[int, Any] | None = None,
        night_setback: NightSetback | None = None,
        slab_upkeep: SlabUpkeep | None = None,
        room_night_pulses: dict[int, Any] | None = None,
        boost_minutes: Any = None,
        min_rest_minutes: Any = None,
        link_up: Callable[[], bool] | None = None,
        acked: bool = False,
    ) -> None:
        self._send = send_command
        # RS-485: 보낸 명령은 ACK 로 확인돼요 (큐가 다시 보내요). 그래서 다른
        # 켜짐이 읽히면 다시 보내지 않고 늘 사람으로 봐요.
        # RS-485: a sent command is confirmed by its ACK (the queue resends),
        # so a different on/off read later is always a person, never resent.
        self._acked = acked
        # 서버가 안 받아 주는 동안은 틱을 건너뛰어요 (명령이 다 실패해요).
        # Ticks are skipped while the server is down; every command would fail.
        self._link_up = link_up
        # 방별 야간 펄스 (없는 방은 집 전체 값, 0 은 한도 없음).
        # Per-room night pulses (absent: the house value; 0: exempt).
        self._room_night: dict[int, float] = {}
        for room, value in (room_night_pulses or {}).items():
            pulses = clamp_room_night(value)
            if pulses is not None:
                self._room_night[int(room)] = pulses
        # 부스트 길이 (분) / Boost length in minutes.
        self.boost_minutes: float = clamp_boost_minutes(
            BOOST_DEFAULT_MIN if boost_minutes in (None, "") else boost_minutes
        )
        # 듀티 사이클 최소 휴지 (분) / Duty cycle minimum rest in minutes.
        self.min_rest_minutes: float = clamp_min_rest_minutes(min_rest_minutes)
        # 바닥 유지 펄스 (기기 페이지에서 정해 옵션에 저장).
        # Slab upkeep, set on the device page and saved in the options.
        self.upkeep: SlabUpkeep = slab_upkeep or SlabUpkeep()
        # 야간 setback (기기 페이지에서 정해 옵션에 저장).
        # Night setback, set on the device page and saved in the options.
        self.setback: NightSetback = night_setback or NightSetback()
        self._setback_was = False
        # 펄스 순서 (옵션). 비어 있으면 방마다 따로 돌아요.
        # The pulse order option; empty means every room runs on its own.
        self.pulse_order: list[int] = self._parse_order(pulse_order)
        # 지금 이어서 펄스할 방들, 아직 차례가 안 온 순서대로.
        # The rooms still waiting their turn in the current chain.
        self._chain: list[int] = []
        # 끈 뒤 CHECK_DELAY_S 에 방을 한 번 읽어 끄기가 먹었는지 봐요. 그 밖에는
        # 명령 앞뒤로 읽지 않아요 (서버 요청을 줄이려고요).
        # Reads a room once, CHECK_DELAY_S after an off, to see that it took.
        # There are no other reads around commands, to keep server calls down.
        self._refresh = refresh
        self.pulse_s: int = self._pulse_seconds(pulse_min)
        # 방마다 밸브 열림 시간 (기기 페이지에서 정해 옵션에 저장). 없는 방은
        # 기본값이에요. Per-room valve open times (set on the device page,
        # saved in the options); a room without one uses the default.
        self._room_pulse_s: dict[int, int] = {
            int(room): self._pulse_seconds(minutes)
            for room, minutes in (room_pulse_min or {}).items()
            if minutes not in (None, "")
        }
        self._on_state_change = on_state_change
        self.rooms: dict[int, RoomDutyCycleState] = {}
        self._stop_event: asyncio.Event = asyncio.Event()
        # 틱 루프 깨우기: 프리셋 변경과 정지 시 set. Set on a preset change
        # and on stop, so an idle loop wakes at once.
        self._wake: asyncio.Event = asyncio.Event()
        self._task: asyncio.Task | None = None

    # ----- lifecycle --------------------------------------------------------

    def start(self, hass: Any) -> None:
        """틱 루프 시작 — Start the tick loop."""
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = hass.loop.create_task(self._run())
        LOGGER.info(
            "듀티 사이클 컨트롤러 시작 — DutyCycleController started "
            "(per-room presets)"
        )

    async def stop(self) -> None:
        """틱 루프 정지 / Stop the tick loop.

        아무것도 보내지 않아요. 펄스 중이던 방은 월패드가 자기 설정 온도까지
        데우고, HA 가 다시 시작하면 그 펄스를 이어서 닫아요. 끄기를 보내면 HA 가
        돌아오지 않을 때 방이 계속 식어요.
        Nothing is sent. A room mid-pulse is heated by the wall unit up to its
        own setpoint, and when HA starts again it carries on and closes that
        pulse. Sending off instead would leave the room cold if HA never came
        back.
        """
        self._stop_event.set()
        self._wake.set()
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=5)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
            self._task = None
        pulsing = sorted(
            st.room for st in self.rooms.values()
            if self._driving(st) and st.last_sent_phase is True
        )
        if pulsing:
            LOGGER.info(
                "듀티 사이클 정지: 펄스 중인 방 %s 은 월패드 설정 온도까지 데워요 / "
                "duty cycle stopped; room(s) %s mid-pulse heat up to the wall "
                "setpoint until HA is back", pulsing, pulsing,
            )

    # ----- public API -------------------------------------------------------

    @staticmethod
    def _norm_room(room: Any) -> int:
        """객실 키 정규화 — Coerce ``room`` to int for consistent dict keys.

        Internally ``self.rooms`` is keyed by int. The dispatcher path
        already passes int (from ROOM_PROBE_RANGE / parsed device_id), but
        external callers occasionally hand in ``info.room`` which is a
        display *string* ("1"). Without coercion that would silently
        create a parallel keyspace (one entry under int 1, another under
        "1"), each invisible to the other. Coerce on every entry so the
        controller stays single-keyspace regardless of caller discipline.
        """
        try:
            return int(room)
        except (TypeError, ValueError):
            LOGGER.warning(
                "DutyCycleController: non-numeric room key %r — coercing to 0",
                room,
            )
            return 0

    def set_preset(self, room: int, preset: str) -> PresetProfile:
        """객실 프리셋 변경 — Change a room's preset; returns the active profile.

        The canonical setpoint of the new preset becomes the user_setpoint
        unless the user explicitly sets a different value with ``set_setpoint``.
        """
        room = self._norm_room(room)
        setpoint = None
        if preset in LEGACY_PRESETS:
            # 예전 이름은 새 프리셋과 그 온도로 / An old name moves to the new
            # preset at its temperature.
            preset, setpoint = LEGACY_PRESETS[preset]
        if preset not in PRESET_PROFILES:
            LOGGER.warning("Unknown preset %r; falling back to 'none'", preset)
            preset = PRESET_NONE
        st = self._get_or_create(room)
        st.preset = preset
        st.paused = False
        st.boost_until = None
        st.sent = None
        st.user_setpoint = (
            setpoint if setpoint is not None
            else PRESET_PROFILES[preset].canonical_setpoint_c
        )
        # 프리셋 전환 시 다음 틱에서 바로 결정하도록 phase 를 reset 합니다.
        # Reset the phase so the next tick decides at once.
        st.last_sent_phase = None
        self._wake.set()
        if self._on_state_change is not None:
            self._on_state_change(room, st)
        LOGGER.info(
            "듀티 사이클 객실 %s → preset %s (setpoint=%.1f°C, pulse=%ds)",
            room, preset, st.user_setpoint, self.pulse_for(room),
        )
        return PRESET_PROFILES[preset]

    def command_temp(self, room: int, setpoint: float) -> float:
        """이 방에 켜기/끄기와 함께 보낼 온도 / The temperature to send with an
        on or off for this room.

        프리셋이 걸린 방 (쉬는 중 포함) 은 월패드에 있는 설정 온도를 그대로
        보내서 바꾸지 않아요. HA 목표 온도는 방 센서로 맞추는 값이라 월패드에
        쓰지 않아요. 아직 못 읽었거나 프리셋이 없으면 받은 온도예요.
        A room on a preset (paused too) gets the setpoint already on the wall
        unit, so it is left alone: the HA target is matched on the room sensor
        and is never written to the wall. Until the first read, or without a
        preset, it is the given setpoint.
        """
        st = self.rooms.get(self._norm_room(room))
        if (
            st is not None and PRESET_PROFILES[st.preset].active
            and st.wall_setpoint is not None
        ):
            return st.wall_setpoint
        return setpoint

    def turn_off(self, room: int, setpoint: float) -> None:
        """방을 끄면 프리셋은 쉬어요 / Turning a room off pauses its preset.

        프리셋은 기억해 두고, 켜면 다시 돌아요. 끄는 명령은 호출한 쪽이
        ``off/<command_temp>`` 로 보내요.
        The preset is remembered and resumes when the room is turned on. The
        caller sends ``off/<command_temp>`` itself.
        """
        room = self._norm_room(room)
        st = self._get_or_create(room)
        if not PRESET_PROFILES[st.preset].active or st.paused:
            return
        temp = self.command_temp(room, setpoint)
        st.paused = True
        st.boost_until = None
        st.last_sent_phase = None
        st.check_at = None
        self._mark_sent(st, False, temp)
        if self._on_state_change is not None:
            self._on_state_change(room, st)
        LOGGER.info("듀티 사이클 객실 %s: 꺼서 쉬어요 / paused (%s)", room, st.preset)

    def resume(self, room: int, setpoint: float) -> bool:
        """쉬던 프리셋을 다시 켜요 / Resume a paused preset at this setpoint.

        쉬는 프리셋이 없으면 False 이고, 호출한 쪽이 평소대로 켜요.
        False when no preset is paused; the caller then turns the room on as
        usual.
        """
        room = self._norm_room(room)
        st = self.rooms.get(room)
        if st is None or not st.paused:
            return False
        st.paused = False
        st.user_setpoint = setpoint
        st.last_sent_phase = None  # 바로 결정 / decide on the next tick
        self._wake.set()
        if self._on_state_change is not None:
            self._on_state_change(room, st)
        LOGGER.info(
            "듀티 사이클 객실 %s: 다시 켜요 / resumed %s (setpoint=%.1f°C)",
            room, st.preset, setpoint,
        )
        return True

    def wall_report(self, room: int, on: bool, setpoint: float) -> None:
        """폴링한 월패드 상태로 벽 조작을 알아차려요 / Notice changes made
        at the wall from a polled wallpad state.

        펄스는 켜기/끄기만 바꾸고 월패드 설정 온도는 그대로 실어 보내요. 그래서
        설정 온도가 바뀌었으면 늘 사람이에요:
          - away / frost 는 사람이 왔다는 뜻이라 프리셋이 끝나고 월패드가 맡아요.
          - 다른 프리셋에서는 다음 펄스부터 그 온도를 실어 보내요. HA 목표는
            그대로예요 (방 센서로 맞추는 값이에요).
        켜짐이 마지막 명령과 다르면:
          - 확인 전의 끄기면 안 먹은 거라 RESEND_LIMIT 번까지 다시 보내요.
          - 확인 전의 켜기면 펄스가 끝난 걸로 쳐요 (켜기는 다시 읽지 않아서
            안 먹은 건지 벽에서 끈 건지 알 수 없어요).
          - 확인된 뒤면 사람이에요. 쉬는 중에 켜면 바로 판단하고, 펄스 중에
            끄면 프리셋이 쉬어요 (frost 는 펄스만 끝내요).
          - RS-485 는 ACK 로 이미 확인돼서 CHECK_MIN_S 뒤에는 늘 사람이에요.

        Pulses change only on and off and carry the wall setpoint unchanged,
        so a different setpoint is always a person:
          - On away and frost it means someone is home: the preset ends and
            the wall unit takes over.
          - On other presets the next pulses carry the new setpoint. The HA
            target stays (it is matched on the room sensor).
        When on/off differs from the last command:
          - An unconfirmed off did not take: it is sent again, up to
            RESEND_LIMIT times.
          - An unconfirmed on counts as the pulse ending (ons aren't read
            back, so a failed on and an off at the wall look the same).
          - After the command was confirmed it is a person. On during a rest
            or pause decides at once; off during a pulse pauses the preset
            (frost only ends the pulse).
          - On RS-485 the ACK already confirmed it, so after CHECK_MIN_S it
            is always a person.
        """
        room = self._norm_room(room)
        st = self._get_or_create(room)
        report = (bool(on), float(setpoint))
        st.last_report = report
        if not PRESET_PROFILES[st.preset].active:
            return
        sent = st.sent
        if sent is None:
            if st.paused:
                st.sent = report  # 재시작 뒤 첫 읽기 / first read after a restart
                st.confirmed = True
            elif st.last_sent_phase is not None:
                # 재시작하기 전의 상태를 이어서 처리하는 중이에요. 월패드 상태가
                # 그대로면 유지하고, 다르면 예전처럼 바로 다시 정해요.
                # Carrying on the phase from before a restart. If the wallpad
                # agrees, keep it; if not, decide afresh as before.
                if report[0] == st.last_sent_phase:
                    st.sent = report
                    st.confirmed = True
                else:
                    st.last_sent_phase = None
                    self._wake.set()
            return
        new_temp = abs(report[1] - sent[1]) >= 1
        if report[0] == sent[0]:
            st.sent = report
            st.confirmed = True
            st.resends = 0
            if new_temp:
                self._wall_setpoint_changed(st, sent[1], report[1])
            return
        now = datetime.now()
        if not st.confirmed:
            if (
                st.sent_at is not None
                and (now - st.sent_at).total_seconds() < CHECK_MIN_S
            ):
                return
        if not st.confirmed and not self._acked:
            if sent[0]:
                # 켜기가 안 보여요: 안 먹었거나 벽에서 껐어요. 켜기는 다시
                # 보내지 않고 펄스가 끝난 걸로 쳐요. 빠진 열은 다음 펄스가 메워요.
                # The on doesn't show: it didn't take, or someone turned the
                # room off at the wall. Ons aren't sent again; the pulse
                # counts as over and the next one makes up the heat.
                LOGGER.info(
                    "듀티 사이클 객실 %s: 켜기가 안 보여서 펄스를 끝내요 / the on "
                    "doesn't show, ending the pulse", room,
                )
                st.sent = report
                st.confirmed = True
                if st.last_sent_phase is True:
                    st.last_sent_phase = False
                    st.phase_started_at = now
                return
            if st.resends >= RESEND_LIMIT:
                if st.resends == RESEND_LIMIT:
                    st.resends += 1  # 한 번만 알려요 / warn once
                    LOGGER.warning(
                        "듀티 사이클 객실 %s: 다시 보내도 끄기가 안 먹었어요. 다음 "
                        "명령까지 기다려요 / the off still didn't take after "
                        "sending it again; leaving it to the next command", room,
                    )
                return
            # 서버가 ok 라고 하고도 끄지 않았어요. 벽 조작이 아니에요.
            # The server said ok without applying the off; not a change at
            # the wall.
            LOGGER.warning(
                "듀티 사이클 객실 %s: 끄기가 안 먹어서 다시 보내요 / the off "
                "didn't take, sending it again", room,
            )
            st.resend = True
            self._wake.set()
            return
        LOGGER.info(
            "듀티 사이클 객실 %s: 벽에서 바꿈 / changed at the wall: %s -> %s",
            room, "on" if sent[0] else "off", "on" if report[0] else "off",
        )
        st.sent = report
        st.confirmed = True
        st.check_at = None
        if new_temp and st.preset in WALL_ENDS_PRESET:
            self._end_at_wall(st)
            return
        if report[0]:
            st.paused = False
            st.last_sent_phase = None
        elif st.preset == PRESET_FROST:
            st.last_sent_phase = False
            st.phase_started_at = now
        else:
            st.paused = True
            st.last_sent_phase = None
        self._wake.set()

    def _wall_setpoint_changed(
        self, st: RoomDutyCycleState, was: float, now_c: float
    ) -> None:
        """벽에서 설정 온도를 바꿨어요 / The setpoint was changed at the wall."""
        if st.preset in WALL_ENDS_PRESET:
            LOGGER.info(
                "듀티 사이클 객실 %s: 벽에서 온도를 바꿔서 %s 가 끝나요 / the "
                "setpoint changed at the wall (%g -> %g), ending %s",
                st.room, st.preset, was, now_c, st.preset,
            )
            self._end_at_wall(st)
            return
        LOGGER.info(
            "듀티 사이클 객실 %s: 월패드 설정 온도 %g -> %g. 펄스가 이 온도를 "
            "실어 보내요 / wall setpoint %g -> %g; pulses carry it from now on "
            "(the HA target is unchanged)",
            st.room, was, now_c, was, now_c,
        )
        st.wall_low = False

    def _end_at_wall(self, st: RoomDutyCycleState) -> None:
        """사람이 와서 프리셋이 끝나요 / Someone is home: the preset ends and
        the wall unit runs the room. The read that saw it writes the state."""
        st.preset = PRESET_NONE
        st.paused = False
        st.last_sent_phase = None
        st.sent = None
        st.check_at = None

    def _mark_sent(self, st: RoomDutyCycleState, on: bool, temp: float) -> None:
        st.resend = False
        st.resends = 0
        st.confirmed = False
        st.sent = (on, float(temp))
        st.sent_at = datetime.now()

    def restore_room(
        self, room: int, preset: str, setpoint: float | None = None,
        heating: bool = False, pulse_at: datetime | None = None,
    ) -> bool:
        """HA 재시작 후 객실 상태 복원 — Restore a room's state after a restart.

        ``set_preset`` + ``set_setpoint`` 을 한 번에 처리합니다. 순서가
        중요합니다: ``set_preset`` 은 user_setpoint 를 프리셋의 표준값으로
        되돌리므로, 사용자가 직접 지정한 온도는 그 *뒤에* 다시 넣어야 합니다.

        ``pulse_at``(재시작 전 마지막 펄스 시각) 값이 있으면 그 펄스와 휴지를
        이어서 처리해요. 재시작할 때마다 펄스가 불필요하게 하나 더 열리지 않게
        하려는 거예요. 처음 읽었을 때 월패드 상태가 다르면 예전처럼 바로 다시
        정하고, 값이 없으면 첫 번째 tick(≤30 s)에서 바로 정해요.

        Combines ``set_preset`` + ``set_setpoint``. Order matters:
        ``set_preset`` resets user_setpoint to the preset's canonical value, so
        a user-chosen temperature has to be re-applied *after* it.

        With ``pulse_at`` (when the last pulse opened before the restart) the
        room carries on that pulse and its rest, so each restart doesn't open
        an extra pulse. If the first read shows the wallpad disagreeing, it
        decides afresh as before. Without it, the first tick (≤30 s away)
        decides at once.

        ``heating`` False (the room was off) restores the preset paused.

        Returns True when a preset was restored.
        """
        room = self._norm_room(room)
        if preset not in PRESET_PROFILES and preset not in LEGACY_PRESETS:
            LOGGER.warning(
                "복원할 수 없는 프리셋 — cannot restore unknown preset %r for "
                "room %s; leaving the room on 'none'",
                preset, room,
            )
            return False
        if preset == PRESET_NONE:
            # 'none' 은 기본 상태라 복원할 것이 없어요.
            # 'none' is the default, with nothing to restore.
            return False

        self.set_preset(room, preset)
        if setpoint is not None:
            self.set_setpoint(room, setpoint)
        if not heating:
            # 꺼져 있던 방은 프리셋을 기억한 채 쉬어요. 화면도 쉬는 상태로 고쳐요.
            # A room that was off keeps its preset, paused, and the display
            # shows it paused.
            self.rooms[room].paused = True
            if self._on_state_change is not None:
                self._on_state_change(room, self.rooms[room])
        elif pulse_at is not None and pulse_at <= datetime.now():
            st = self.rooms[room]
            st.pulse_at = pulse_at
            ends = pulse_at + timedelta(seconds=self.pulse_for(room))
            if datetime.now() < ends:
                st.last_sent_phase, st.phase_started_at = True, pulse_at
            else:
                st.last_sent_phase, st.phase_started_at = False, ends
        LOGGER.info(
            "듀티 사이클 복원 — restored room %s to preset '%s' (setpoint=%.1f°C); "
            "first tick re-asserts within %ds",
            room, preset, self.rooms[room].user_setpoint, TICK_INTERVAL_S,
        )
        return True

    def set_setpoint(self, room: int, setpoint: float) -> None:
        """사용자 setpoint 변경 — User changed the setpoint via HA."""
        room = self._norm_room(room)
        st = self._get_or_create(room)
        st.user_setpoint = setpoint
        if self._on_state_change is not None:
            self._on_state_change(room, st)
        LOGGER.info("듀티 사이클 객실 %s setpoint → %.1f°C", room, setpoint)

    def upsert_current_temp(
        self, room: int, current_temp: float | None, now: datetime | None = None
    ) -> None:
        """폴링 시 호출 — Called from polling to update the measured temp."""
        if current_temp is None:
            return
        room = self._norm_room(room)
        st = self._get_or_create(room)
        st.current_temp = current_temp
        now = now or datetime.now()
        st.wall_samples.append((now, current_temp))
        # 평균 창 앞의 값 하나는 남겨요 / Keep one value from before the window.
        cutoff = now - timedelta(seconds=WALL_MEAN_S)
        while len(st.wall_samples) > 1 and st.wall_samples[1][0] <= cutoff:
            st.wall_samples.pop(0)
        st.learn(now)

    def set_sensor_temp(
        self, room: int, temp: float | None, at: datetime | None = None
    ) -> None:
        """실내 센서 값 갱신: Update the mapped room sensor's reading.

        ``at``은 센서가 마지막으로 보고한 시각이에요 (없으면 지금). None 값은
        unavailable/unknown이라는 뜻이라 마지막 값을 그대로 두고, 시간이
        지나면 월패드 추정값으로 넘어가요 (SENSOR_HOLD_S). 틱은 깨우지 않아요.
        ``at`` is when the sensor last reported (now if not given). A None
        value means unavailable/unknown: the last value stays and control
        moves to the wallpad estimate as it ages (SENSOR_HOLD_S). The tick is
        not woken: the next 30 s tick picking up the value is soon enough.

        unavailable 뒤에 똑같은 값이 돌아오면 저장돼 있던 값일 수 있어서,
        보고가 한 번 더 올 때까지 살아난 것으로 치지 않아요.
        An identical value right after unavailable may be a cached one, so
        the sensor does not count as back until it reports once more.
        """
        st = self._get_or_create(self._norm_room(room))
        if temp is None:
            st.sensor_lost = True
            st.sensor_echo_at = None
            return
        at = at or datetime.now()
        if st.sensor_lost and temp == st.sensor_temp:
            if st.sensor_echo_at is None:
                st.sensor_echo_at = at
            if at <= st.sensor_echo_at:
                return
        st.sensor_lost = False
        st.sensor_echo_at = None
        st.note_report(at)
        st.sensor_temp = temp
        st.sensor_at = at
        st.learn(datetime.now())

    def clear_sensor(self, room: int) -> None:
        """방 센서를 뺐거나 바꿨어요 / The room sensor was removed or changed:
        forget its value and the learned difference."""
        st = self._get_or_create(self._norm_room(room))
        st.sensor_temp = None
        st.sensor_at = None
        st.sensor_lost = False
        st.sensor_echo_at = None
        st.offset_samples.clear()
        st.report_gaps.clear()
        st.on_estimate = False

    def seed_sensor_history(
        self,
        room: int,
        wall: list[tuple[datetime, float]],
        sensor: list[tuple[datetime, float | None]],
    ) -> int:
        """기록에서 월패드와 센서의 차이를 미리 배워요 / Learn the wallpad
        difference from recorded history, so a restart does not start blank.

        ``wall`` and ``sensor`` are (time, value) rows in time order; a None
        sensor value is a row where it was unavailable. Samples are taken
        every 10 min where the sensor had a row in the hour before (its rows
        are changes, so a steady sensor can be quiet that long). Returns how
        many samples were added. Samples the room already learned live are
        kept, with the history before them.
        """
        st = self._get_or_create(self._norm_room(room))
        if not wall or not sensor:
            return 0
        sensor = drop_echoes(sensor)
        # 기록은 값이 바뀔 때만 남아서 간격이 실제보다 길어요: 줄어들 수는
        # 있어도 너무 짧게 잡지는 않아요. 실시간 간격이 뒤에 이어져요.
        # Recorded rows are changes, so these gaps run long, never short;
        # live gaps follow them.
        live_gaps = st.report_gaps
        st.report_gaps = [
            (b[0] - a[0]).total_seconds()
            for a, b in zip(sensor, sensor[1:])
            if a[1] is not None and b[1] is not None and b[0] > a[0]
        ] + live_gaps
        del st.report_gaps[:-CADENCE_KEEP]
        within = max(3600, st.fresh_s())
        start = max(wall[0][0], sensor[0][0])
        end = datetime.now()
        samples: list[tuple[datetime, float]] = []
        i = 0
        u = start + timedelta(seconds=WALL_MEAN_S)
        while u <= end:
            while i + 1 < len(sensor) and sensor[i + 1][0] <= u:
                i += 1
            t, v = sensor[i]
            if v is not None and t <= u and (u - t).total_seconds() <= within:
                mean = time_weighted_mean(wall, u - timedelta(seconds=WALL_MEAN_S), u)
                if mean is not None:
                    samples.append((u, round(mean - v, 3)))
            u += timedelta(seconds=OFFSET_SAMPLE_S)
        cutoff = datetime.now() - timedelta(seconds=OFFSET_WINDOW_S)
        # 이미 배운 값 앞의 기록만 써요 / Only history from before the live samples.
        live_from = st.offset_samples[0][0] if st.offset_samples else end
        history = [s for s in samples if cutoff <= s[0] < live_from]
        st.offset_samples = history + st.offset_samples
        if not st.wall_samples:
            recent = [w for w in wall if w[0] >= end - timedelta(seconds=WALL_MEAN_S)]
            before = [w for w in wall if w[0] < end - timedelta(seconds=WALL_MEAN_S)]
            st.wall_samples = before[-1:] + recent
        return len(history)

    def get_room(self, room: int) -> RoomDutyCycleState | None:
        return self.rooms.get(self._norm_room(room))

    def any_active(self) -> bool:
        """듀티 사이클로 제어 중인 방이 하나라도 있는가 / Is any room being
        duty-cycled (on a preset, not paused)?"""
        return any(self._driving(st) for st in self.rooms.values())

    def is_active_for(self, room: int) -> bool:
        """이 객실이 듀티 사이클로 제어 중인가? — Does the duty-cycle controller currently drive this room?"""
        st = self.rooms.get(self._norm_room(room))
        if st is None:
            return False
        return self._driving(st)

    def has_preset(self, room: int) -> bool:
        """프리셋이 걸려 있는가 (쉬는 중 포함) / Is the room on a preset,
        paused or not? Such a room is read every 5 min so a change at the
        wall is noticed soon."""
        st = self.rooms.get(self._norm_room(room))
        return st is not None and PRESET_PROFILES[st.preset].active

    @staticmethod
    def _driving(st: RoomDutyCycleState) -> bool:
        """제어기가 이 방을 돌리는가 / Is the controller running this room?"""
        return PRESET_PROFILES[st.preset].active and not st.paused

    def pulse_for(self, room: int) -> int:
        """이 방의 밸브 열림 시간 (초) / This room's valve open time in seconds."""
        return self._room_pulse_s.get(room, self.pulse_s)

    def set_valve_open_minutes(self, room: int, minutes: float) -> None:
        """기기 페이지에서 바꾼 밸브 열림 시간 / Valve open time set on the
        device page. It applies at once, to a pulse already running too."""
        room = self._norm_room(room)
        self._room_pulse_s[room] = self._pulse_seconds(minutes)
        LOGGER.info(
            "듀티 사이클 객실 %s: 밸브 열림 시간 / valve open time %ds",
            room, self._room_pulse_s[room],
        )
        if (st := self.rooms.get(room)) is not None and self._on_state_change:
            self._on_state_change(room, st)

    def target_for(self, st: RoomDutyCycleState, now: datetime | None = None) -> float:
        """제어 목표 / The temperature the room is controlled to."""
        return st.user_setpoint

    def night_capped(self, room: int | None, now: datetime | None = None) -> bool:
        """야간 setback 이 이 방의 펄스를 줄이는 중인가 / Is the night setback
        capping this room's pulses? Only rooms on the Duty cycle preset; Away
        and Frost keep their own pace."""
        st = self.rooms.get(room) if room is not None else None
        now = now or datetime.now()
        return (
            st is not None
            and st.preset == PRESET_DUTY_CYCLE
            and self.night_pulses_for(st.room) is not None
            and not self.boosting(st, now)
            and self.setback.active(now)
        )

    def night_pulses_for(self, room: int) -> float | None:
        """이 방의 야간 시간당 펄스, 한도가 없으면 None / This room's night
        pulses an hour, or None when the room is exempt."""
        pulses = self._room_night.get(room, self.setback.pulses_per_hour)
        return None if pulses <= NIGHT_ROOM_EXEMPT else pulses

    def room_night_setting(self, room: int) -> float | None:
        """저장된 방별 값: None 은 집 값, 0 은 한도 없음 / The saved per-room
        value: None follows the house, 0 is exempt."""
        return self._room_night.get(self._norm_room(room))

    def set_room_night_pulses(self, room: int, value: Any) -> None:
        """기기 페이지에서 바꾼 방별 야간 펄스 / Per-room night pulses set on
        the device page: None follows the house, 0 exempts the room."""
        room = self._norm_room(room)
        pulses = clamp_room_night(value)
        if pulses is None:
            self._room_night.pop(room, None)
        else:
            self._room_night[room] = pulses
        LOGGER.info(
            "듀티 사이클 객실 %s: 야간 펄스 / night pulses %s", room,
            "house" if pulses is None else ("exempt" if pulses == 0 else f"{pulses:g}/h"),
        )
        if (st := self.rooms.get(room)) is not None and self._on_state_change:
            self._on_state_change(room, st)
        self._wake.set()

    # ----- boost -----------------------------------------------------------

    @staticmethod
    def boosting(st: RoomDutyCycleState | None, now: datetime | None = None) -> bool:
        """부스트 중인가 / Is a boost running in this room?"""
        return (
            st is not None
            and st.boost_until is not None
            and (now or datetime.now()) < st.boost_until
        )

    def boost_until(self, room: int) -> datetime | None:
        st = self.rooms.get(self._norm_room(room))
        return st.boost_until if self.boosting(st) else None

    def start_boost(self, room: int, minutes: float | None = None) -> bool:
        """부스트 시작 / Start a boost; False when the controller is not
        running the room (on 'none', paused, or unknown)."""
        room = self._norm_room(room)
        st = self.rooms.get(room)
        if st is None or not self._driving(st):
            return False
        length = clamp_boost_minutes(self.boost_minutes if minutes is None else minutes)
        st.boost_until = datetime.now() + timedelta(minutes=length)
        LOGGER.info(
            "듀티 사이클 객실 %s: 부스트 %d분 / boost for %d min",
            room, length, length,
        )
        self._wake.set()
        if self._on_state_change is not None:
            self._on_state_change(room, st)
        return True

    def cancel_boost(self, room: int) -> None:
        room = self._norm_room(room)
        st = self.rooms.get(room)
        if st is None or st.boost_until is None:
            return
        st.boost_until = None
        LOGGER.info("듀티 사이클 객실 %s: 부스트 끝 / boost ended", room)
        self._wake.set()
        if self._on_state_change is not None:
            self._on_state_change(room, st)

    def set_boost_minutes(self, minutes: Any) -> None:
        """기기 페이지에서 바꾼 부스트 길이 (다음 부스트부터) / Boost length
        set on the device page; applies to the next boost."""
        self.boost_minutes = clamp_boost_minutes(minutes)

    def restore_extras(
        self, room: int, trim_c: Any = None, boost_until: datetime | None = None
    ) -> None:
        """재시작 전 보정값과 부스트 / The trim and boost saved before a restart.

        끝난 부스트는 버려요 / A boost that already ended is dropped.
        """
        st = self.rooms.get(self._norm_room(room))
        if st is None:
            return
        try:
            st.trim_c = max(-TRIM_MAX_C, min(TRIM_MAX_C, float(trim_c)))
        except (TypeError, ValueError):
            pass
        if (
            boost_until is not None
            and self._driving(st)
            and boost_until > datetime.now()
        ):
            st.boost_until = boost_until
        if self._on_state_change is not None:
            self._on_state_change(st.room, st)

    def set_pulse_order(self, value: Any) -> None:
        """기기 페이지에서 바꾼 펄스 순서 / Pulse order changed on the device
        page. A chain already lined up keeps only the rooms still listed."""
        self.pulse_order = self._parse_order(value)
        self._chain = [r for r in self._chain if r in self.pulse_order]
        LOGGER.info(
            "듀티 사이클 펄스 순서 / pulse order: %s",
            ",".join(map(str, self.pulse_order)) or "none",
        )

    def set_night_setback(
        self,
        enabled: bool | None = None,
        start: time | None = None,
        end: time | None = None,
        pulses_per_hour: float | None = None,
    ) -> None:
        """기기 페이지에서 바꾼 야간 setback / Night setback changed on the
        device page. It applies on the next tick."""
        if enabled is not None:
            self.setback.enabled = bool(enabled)
        if start is not None:
            self.setback.start = start
        if end is not None:
            self.setback.end = end
        if pulses_per_hour is not None:
            self.setback.pulses_per_hour = NightSetback.clamp_pulses(pulses_per_hour)
        LOGGER.info(
            "듀티 사이클 야간 setback / night setback: %s %s-%s, %.1f pulses/h",
            "on" if self.setback.enabled else "off",
            self.setback.start.strftime("%H:%M"), self.setback.end.strftime("%H:%M"),
            self.setback.pulses_per_hour,
        )
        self._setback_was = self.setback.active(datetime.now())
        if self._on_state_change:
            for st in self.rooms.values():
                if st.preset == PRESET_DUTY_CYCLE:
                    self._on_state_change(st.room, st)
        self._wake.set()

    def min_rest_s(self, profile: PresetProfile) -> float:
        """이 프리셋의 최소 휴지 (초) / The preset's minimum rest in seconds."""
        if profile.name == PRESET_DUTY_CYCLE:
            return self.min_rest_minutes * 60.0
        return float(profile.min_rest_s)

    def set_min_rest_minutes(self, minutes: Any) -> None:
        """기기 페이지에서 바꾼 최소 휴지, 지금 쉬는 방에도 적용돼요 / Minimum
        rest set on the device page; it applies to a rest already running."""
        self.min_rest_minutes = clamp_min_rest_minutes(minutes)
        LOGGER.info(
            "듀티 사이클 최소 휴지 / duty cycle minimum rest: %g min",
            self.min_rest_minutes,
        )
        if self._on_state_change:
            for st in self.rooms.values():
                if st.preset == PRESET_DUTY_CYCLE:
                    self._on_state_change(st.room, st)
        self._wake.set()

    def rest_s(
        self, profile: PresetProfile, duty: float, room: int | None = None
    ) -> float | None:
        """이 듀티에 필요한 휴지 (초) — The rest this duty calls for, in seconds.

        None 은 펄스가 필요 없다는 뜻 (목표 온도 이상). None means no pulse
        is needed (at or above target).
        """
        upkeep = self.upkeep_rest_s(profile, room)
        if duty <= 0:
            return upkeep
        pulse = self.pulse_s if room is None else self.pulse_for(room)
        rest = self.min_rest_s(profile)
        if duty < 100:
            rest = max(rest, pulse * (100.0 / duty - 1.0))
        if self.night_capped(room):
            # 밤에는 시간당 펄스 수까지만 (방마다 다를 수 있어요) / At night,
            # no more pulses an hour than the room's setback allows.
            rest = max(rest, 3600.0 / self.night_pulses_for(room) - pulse)
        if upkeep is not None:
            # 유지 펄스가 최소한이에요 (야간 한도보다 앞서요).
            # Upkeep is the floor, ahead of the night cap.
            rest = min(rest, upkeep)
        return rest

    def upkeep_rest_s(
        self, profile: PresetProfile, room: int | None
    ) -> float | None:
        """유지 펄스의 가장 긴 휴지 (초), 안 걸리면 None / The longest rest
        slab upkeep allows, in seconds, or None when it does not apply."""
        st = self.rooms.get(room) if room is not None else None
        if (
            not self.upkeep.enabled
            or st is None
            or st.preset != PRESET_DUTY_CYCLE
        ):
            return None
        temp = st.control_temp
        if temp is None or temp > self.target_for(st) + self.upkeep.ceiling_c:
            return None
        return max(
            self.min_rest_s(profile),
            self.upkeep.minutes * 60.0 - self.pulse_for(room),
        )

    def pulses_per_hour(self) -> float:
        """지금 듀티로 모든 방이 시간당 여는 펄스 수 / How many pulses an hour
        all rooms make together at their current duty; paused rooms make none."""
        total = 0.0
        for st in self.rooms.values():
            if not self._driving(st):
                continue
            rest = self.rest_s(PRESET_PROFILES[st.preset], st.target_duty_pct, st.room)
            if rest is not None:
                total += 3600.0 / (self.pulse_for(st.room) + rest)
        return total

    def upkeep_only(self, room: int) -> bool:
        """목표 이상인데 유지 펄스만으로 도는 중 / At or above target, pulsing
        only for slab upkeep."""
        st = self.rooms.get(room)
        return (
            st is not None
            and self._driving(st)
            and st.target_duty_pct <= 0
            and self.upkeep_rest_s(PRESET_PROFILES[st.preset], room) is not None
        )

    def set_upkeep(
        self, minutes: float | None = None, ceiling_c: float | None = None
    ) -> None:
        """기기 페이지에서 바꾼 유지 펄스 / Slab upkeep changed on the device
        page. It applies on the next tick."""
        if minutes is not None:
            self.upkeep.minutes = SlabUpkeep.clamp_minutes(minutes)
        if ceiling_c is not None:
            self.upkeep.ceiling_c = SlabUpkeep.clamp_ceiling(ceiling_c)
        LOGGER.info(
            "듀티 사이클 바닥 유지 / slab upkeep: every %.0f min, up to %.1f C "
            "above target", self.upkeep.minutes, self.upkeep.ceiling_c,
        )
        if self._on_state_change:
            for st in self.rooms.values():
                if st.preset == PRESET_DUTY_CYCLE:
                    self._on_state_change(st.room, st)
        self._wake.set()

    def telemetry(self, room: int) -> dict[str, Any]:
        """엔티티 속성용 값 / Values for the climate entity's attributes.

        듀티 사이클이 아닌 방은 빈 dict. Empty for a room not duty-cycled.
        """
        st = self.get_room(room)
        if st is None or not self._driving(st):
            return {}
        out: dict[str, Any] = {
            "duty_cycle_pct": round(st.target_duty_pct, 1),
            "duty_cycle_valve_open_s": self.pulse_for(st.room),
        }
        rest = self.rest_s(PRESET_PROFILES[st.preset], st.target_duty_pct, st.room)
        if rest is not None:
            out["duty_cycle_rest_s"] = round(rest)
        if st.last_sent_phase is not None:
            out["duty_cycle_phase"] = "on" if st.last_sent_phase else "off"
        if self.night_capped(st.room):
            out["duty_cycle_night_setback"] = True
        if self.upkeep_only(st.room):
            out["duty_cycle_upkeep"] = True
        if st.wall_setpoint is not None:
            out["duty_cycle_wall_setpoint"] = st.wall_setpoint
        if st.wall_low:
            out["duty_cycle_wall_setpoint_low"] = True
        if round(st.trim_c, 2):
            out["duty_cycle_trim"] = round(st.trim_c, 2)
        if self.boosting(st):
            out["duty_cycle_boost_until"] = st.boost_until.astimezone().isoformat(
                timespec="seconds"
            )
        offset = st.wall_offset()
        if offset is not None:
            out["duty_cycle_wallpad_offset"] = round(offset, 2)
        now = datetime.now()
        if st.uses_estimate(now):
            # 센서가 조용해서 추정값을 섞는 중 / The sensor is quiet and the
            # estimate is being blended in.
            if st.sensor_at is not None:
                out["duty_cycle_sensor_quiet_min"] = round(
                    (now - st.sensor_at).total_seconds() / 60
                )
            out["duty_cycle_control_temp"] = st.temp_at(now)
        return out

    def room_temp(self, room: int) -> float | None:
        """방 온도로 보여 줄 값 / The room temperature to show for a room with
        a sensor: what the controller acts on, or None with nothing to go on
        (the caller then decides)."""
        st = self.get_room(room)
        if st is None or (st.sensor_temp is None and st.wall_offset() is None):
            return None
        return st.temp_at(datetime.now())

    # ----- internal --------------------------------------------------------

    @staticmethod
    def _pulse_seconds(pulse_min: float | None) -> int:
        """옵션 값 (분) → 초, 범위 안으로 / Option minutes to seconds, clamped."""
        try:
            minutes = float(pulse_min) if pulse_min is not None else DEFAULT_PULSE_MIN
        except (TypeError, ValueError):
            minutes = DEFAULT_PULSE_MIN
        lo, hi = PULSE_MIN_RANGE
        return int(round(min(max(minutes, lo), hi) * 60))

    @staticmethod
    def _parse_order(value: Any) -> list[int]:
        """옵션 값 "5,3,4,2,1" → 방 번호 목록 / Option text to room numbers.

        숫자가 아닌 것과 중복은 빼요. Non-numbers and repeats are dropped.
        """
        out: list[int] = []
        for part in str(value or "").replace(" ", ",").split(","):
            if part.isdigit() and int(part) not in out:
                out.append(int(part))
        return out

    def _get_or_create(self, room: int) -> RoomDutyCycleState:
        st = self.rooms.get(room)
        if st is None:
            st = RoomDutyCycleState(room=room)
            self.rooms[room] = st
        return st

    async def _run(self) -> None:
        # 듀티 사이클 프리셋이 걸린 방이 없으면 틱이 할 일이 없으므로, 프리셋이
        # 바뀌거나 정지될 때까지 잠듭니다. 틱 자체는 서버에 요청하지 않고
        # 위상 전환 시각만 재며, 명령은 ON/OFF 가 바뀔 때만 보냅니다.
        # With no room on a duty-cycle preset the tick has nothing to do, so
        # sleep until a preset changes or the controller stops. The tick sends
        # no requests itself; it only times phase edges and sends a command
        # when a room switches between ON and OFF.
        while not self._stop_event.is_set():
            self._wake.clear()
            try:
                await self._tick()
            except Exception as ex:  # noqa: BLE001
                LOGGER.exception("duty-cycle tick error: %s", ex)
            timeout = TICK_INTERVAL_S if self.any_active() else None
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=timeout)
            except asyncio.TimeoutError:
                pass

    async def _tick(self) -> None:
        now = datetime.now()
        if self._link_up is not None and not self._link_up():
            # 서버가 안 받아 주는 동안은 열린 밸브를 닫는 것만 해요.
            # While the server refuses us, only close valves that are open.
            await self._close_overdue(now)
            return
        setback = self.setback.active(now)
        if setback != self._setback_was:
            # 시작과 끝에 목표 속성을 바로 바꿔 보여 줘요.
            # Show the changed target attribute at the start and the end.
            self._setback_was = setback
            LOGGER.info(
                "듀티 사이클 야간 setback %s / night setback %s",
                "시작" if setback else "끝", "started" if setback else "ended",
            )
            if self._on_state_change:
                for st in self.rooms.values():
                    if st.preset == PRESET_DUTY_CYCLE:
                        self._on_state_change(st.room, st)
        for state in list(self.rooms.values()):
            if state.check_at is not None and now >= state.check_at:
                await self._check(state)
            if state.resend:
                await self._resend(state)
            if state.boost_until is not None and not self.boosting(state, now):
                # 부스트 시간이 끝났어요 / The boost has run its time.
                state.boost_until = None
                LOGGER.info("듀티 사이클 객실 %s: 부스트 끝 / boost ended", state.room)
                if self._on_state_change is not None:
                    self._on_state_change(state.room, state)
            if not self._driving(state):
                state.trim_at = None
                continue  # 'none' or paused
            profile = PRESET_PROFILES[state.preset]
            self._note_estimate(state, now)
            self._update_trim(state, now)
            if state.current_temp is None or state.wall_setpoint is None:
                # 아직 월패드를 못 읽었어요. 명령에 실을 설정 온도를 모르니
                # 첫 읽기까지 기다려요.
                # The wall unit hasn't been read yet, so the setpoint to carry
                # is unknown; wait for the first read.
                continue
            duty = self._compute_duty(state, profile)
            state.target_duty_pct = duty
            want = self._decide_phase(state, profile, duty, now)
            if (
                want is True
                and state.last_sent_phase is False
                and state.room in self.pulse_order
            ):
                continue  # 순서대로 이어서 / the chain decides when it opens
            if want is None or want == state.last_sent_phase:
                continue
            if state.retry_at is not None and now < state.retry_at:
                continue  # 보내기 실패 뒤 기다리는 중 / backing off a failed send
            await self._apply(state, want, now)
        if self.pulse_order:
            await self._advance_chain()

    def _in_chain(self, st: RoomDutyCycleState) -> bool:
        """순서에 든, 돌아가는 방 / A listed room the controller is running."""
        return (
            st.room in self.pulse_order
            and self._driving(st)
            and st.current_temp is not None
            and st.wall_setpoint is not None
        )

    def _rested(self, st: RoomDutyCycleState, now: datetime, share: float) -> bool:
        """휴지를 이만큼 쉬었나 / Has the room done this share of its rest?"""
        rest = self.rest_s(PRESET_PROFILES[st.preset], st.target_duty_pct, st.room)
        if rest is None:
            return False
        return (now - st.phase_started_at).total_seconds() >= rest * share

    async def _advance_chain(self) -> None:
        """순서대로 이어서 펄스해요 / Pulse the listed rooms back to back.

        순서에 든 방이 펄스 중이면 기다려요. 한 방이 휴지를 다 쉬면, 휴지를
        반 넘게 쉰 방이 모두 줄을 서고 순서대로 하나씩 열어요.
        While a listed room is pulsing, wait. Once one has finished its rest,
        every listed room at least halfway through its rest lines up, and
        they open one at a time in the configured order.
        """
        now = datetime.now()
        rooms = [
            self.rooms[r] for r in self.pulse_order
            if r in self.rooms and self._in_chain(self.rooms[r])
        ]
        if any(st.last_sent_phase for st in rooms):
            return  # 펄스 중 / a pulse is running
        resting = [st for st in rooms if st.last_sent_phase is False]
        if not self._chain:
            if not any(self._rested(st, now, 1.0) for st in resting):
                return
            self._chain = [st.room for st in resting if self._rested(st, now, 0.5)]
            LOGGER.debug("듀티 사이클 순서 / pulse chain: %s", self._chain)
        while self._chain:
            st = self.rooms.get(self._chain.pop(0))
            if st is None or not self._in_chain(st) or st.last_sent_phase is not False:
                continue
            if st.retry_at is not None and now < st.retry_at:
                continue
            profile = PRESET_PROFILES[st.preset]
            st.target_duty_pct = self._compute_duty(st, profile)
            if self.rest_s(profile, st.target_duty_pct, st.room) is None:
                continue
            await self._apply(st, True, datetime.now())
            if st.last_sent_phase:
                return

    @staticmethod
    def _note_estimate(st: RoomDutyCycleState, now: datetime) -> None:
        """센서가 조용해져 추정값을 쓰기 시작하거나 멈출 때 한 번 기록 / Log
        once when a quiet sensor starts or stops being blended with the
        wallpad estimate."""
        using = st.sensor_weight(now) > 0 and st.sensor_temp is not None
        if using == st.on_estimate:
            return
        st.on_estimate = using
        if using and st.estimate(now) is not None:
            LOGGER.info(
                "Room %s sensor quiet for %d min, blending in the wallpad "
                "estimate (wallpad %.2f minus offset %.2f)",
                st.room, (now - st.sensor_at).total_seconds() / 60,
                st.wall_mean(now), st.wall_offset(),
            )
        elif using:
            LOGGER.info(
                "Room %s sensor quiet for %d min and no wallpad offset learned "
                "yet, moving toward the wallpad reading",
                st.room, (now - st.sensor_at).total_seconds() / 60,
            )
        else:
            LOGGER.info("Room %s sensor reporting again", st.room)

    def _compute_duty(self, state: RoomDutyCycleState, profile: PresetProfile) -> float:
        temp = state.control_temp
        if self.boosting(state):
            # 부스트: 너무 따뜻하지 않으면 최대로 / Boost: flat out unless
            # the room is already well above target.
            return 100.0 if temp < self.target_for(state) + BOOST_CEILING_C else 0.0
        error = self.target_for(state) + self._trim(state) - temp
        return max(0.0, min(100.0, (error / profile.proportional_band_c) * 100.0))

    @staticmethod
    def _trim(state: RoomDutyCycleState) -> float:
        """듀티 사이클 프리셋에서만 보정해요 / Only the Duty cycle preset is
        trimmed; Away and Frost guard a floor, not a comfort target."""
        return state.trim_c if state.preset == PRESET_DUTY_CYCLE else 0.0

    def _update_trim(self, state: RoomDutyCycleState, now: datetime) -> None:
        """오차를 천천히 쌓아요 / Sum the error slowly into the trim.

        목표에서 TRIM_GATE_C 안쪽일 때만 쌓아서, 환기나 데우는 중의 큰 오차가
        보정을 끌고 가지 않아요. 야간 한도나 부스트 중에도 멈추고 (일부러 다르게
        데우는 중이니까요), 센서가 조용해 추정값을 쓰는 동안에도 멈춰요.
        Only within TRIM_GATE_C of target, so an airing or a warm-up does
        not drag it along; held too while the night cap or a boost runs,
        since those heat differently on purpose, and while a quiet sensor
        is being estimated, since the estimate's own error would add up.
        """
        last, state.trim_at = state.trim_at, now
        if (
            last is None
            or state.preset != PRESET_DUTY_CYCLE
            or self.boosting(state, now)
            or self.night_capped(state.room, now)
            or state.uses_estimate(now)
        ):
            return
        temp = state.control_temp
        if temp is None:
            return
        error = self.target_for(state) - temp
        if abs(error) > TRIM_GATE_C:
            return
        if state.wall_low and error > 0:
            # 월패드 설정 온도에 막혀 못 데우는 중이에요. 줄이기만 해요.
            # The wall setpoint is blocking the pulses, so the shortfall says
            # nothing about the duty: only let the trim come down.
            return
        dt = min(max((now - last).total_seconds(), 0.0), TRIM_MAX_STEP_S)
        state.trim_c = max(
            -TRIM_MAX_C, min(TRIM_MAX_C, state.trim_c + error * dt / TRIM_TAU_S)
        )

    def _decide_phase(
        self,
        state: RoomDutyCycleState,
        profile: PresetProfile,
        duty: float,
        now: datetime,
    ) -> bool | None:
        """켤지 끌지, 그대로면 None / On, off, or None to leave it as is."""
        phase = state.last_sent_phase
        if phase is None:
            # 프리셋을 막 골랐거나 재시작 직후: 바로 결정해요.
            # A preset was just picked, or HA restarted: decide now.
            return duty > 0
        elapsed = (now - state.phase_started_at).total_seconds()
        if phase:
            if elapsed < self.pulse_for(state.room):
                return None  # 펄스는 끝까지 / a pulse runs its full length
            # 아무리 낮아도 펄스 뒤엔 쉬어요. 계속 열면 물값만 나가요.
            # Always rest after a pulse, however cold: holding the valve open
            # only sends hot water out the return.
            return False
        rest = self.rest_s(profile, duty, state.room)
        if rest is None or elapsed < rest:
            return None
        return True

    async def _resend(self, state: RoomDutyCycleState) -> None:
        """안 먹은 명령을 그대로 다시 보내요 / Send a command that did not
        take again, unchanged; the phase timing stays as it was. An off is
        checked again with one more read."""
        state.resend = False
        if state.sent is None or not PRESET_PROFILES[state.preset].active:
            return
        on, temp = state.sent
        state.resends += 1
        try:
            await self._send(state.room, f"{'on' if on else 'off'}/{temp:g}")
        except Exception as ex:  # noqa: BLE001
            LOGGER.warning("duty-cycle resend failed for room %s: %s", state.room, ex)
            return
        state.sent_at = datetime.now()
        if not on and self._refresh is not None:
            state.check_at = state.sent_at + timedelta(seconds=CHECK_DELAY_S)

    async def _check(self, state: RoomDutyCycleState) -> None:
        """끈 뒤 한 번 읽어요 / The one read after an off. wall_report sees
        what it shows and sends the off again if it did not take."""
        state.check_at = None
        if self._refresh is None:
            return
        try:
            await asyncio.wait_for(self._refresh(state.room), timeout=REFRESH_TIMEOUT_S)
        except Exception as ex:  # noqa: BLE001
            LOGGER.debug("room %s check read failed: %s", state.room, ex)

    async def _close_overdue(self, now: datetime) -> None:
        """서버가 안 받아 줄 때: 펄스가 끝난 방만 닫아요 / While the server
        refuses us, close only the rooms whose pulse is over; everything else
        waits. Failed tries back off up to SEND_RETRY_S[-1]."""
        for state in list(self.rooms.values()):
            if not self._driving(state) or state.last_sent_phase is not True:
                continue
            if (now - state.phase_started_at).total_seconds() < self.pulse_for(state.room):
                continue
            if state.retry_at is not None and now < state.retry_at:
                continue
            await self._apply(state, False, now)

    async def _apply(
        self, state: RoomDutyCycleState, should_be_on: bool, now: datetime
    ) -> None:
        """월패드에 켜기/끄기 전송 / Send the on or off.

        온도는 월패드에 있는 설정 온도를 그대로 실어서 바꾸지 않아요. 밸브는 그
        온도가 월패드 온도보다 높아야 열려서, 아니면 한 번 알려요. 끄면
        CHECK_DELAY_S 뒤에 한 번 읽어 확인해요.
        The command carries the setpoint already on the wall unit, so it never
        changes. The valve opens only while that setpoint is above the
        wallpad's reading, so a warning goes out once when it isn't. An off is
        checked with one read CHECK_DELAY_S later.
        """
        temp = state.wall_setpoint
        if temp is None:
            return
        verb = "on" if should_be_on else "off"
        ctrl = f"{verb}/{temp:g}"
        if should_be_on:
            self._note_wall_low(state, temp)
        LOGGER.debug(
            "듀티 사이클 객실 %s → %s (preset=%s, duty=%.1f%%, pulse=%ds, "
            "wallpad=%s, sensor=%s, target=%.1f, sent=%s)",
            state.room, "ON" if should_be_on else "OFF", state.preset,
            state.target_duty_pct, self.pulse_for(state.room), state.current_temp,
            state.sensor_temp, state.user_setpoint, ctrl,
        )
        try:
            await self._send(state.room, ctrl)
        except Exception as ex:  # noqa: BLE001
            wait = SEND_RETRY_S[min(state.send_fails, len(SEND_RETRY_S) - 1)]
            state.send_fails += 1
            state.retry_at = now + timedelta(seconds=wait)
            (LOGGER.warning if state.send_fails == 1 else LOGGER.debug)(
                "duty-cycle %s failed for room %s, trying again in %d s: %s",
                verb, state.room, wait, ex,
            )
            return
        if state.send_fails:
            LOGGER.info("duty-cycle commands for room %s go through again", state.room)
        state.send_fails = 0
        state.retry_at = None
        state.last_sent_phase = should_be_on
        state.phase_started_at = now
        if should_be_on:
            state.pulse_at = now
        self._mark_sent(state, should_be_on, temp)
        state.check_at = (
            now + timedelta(seconds=CHECK_DELAY_S)
            if not should_be_on and self._refresh is not None else None
        )
        if self._on_state_change is not None:
            self._on_state_change(state.room, state)

    @staticmethod
    def _note_wall_low(state: RoomDutyCycleState, temp: float) -> None:
        """월패드 설정 온도가 월패드 온도보다 높지 않으면 한 번 알려요 / Warn
        once when the wall setpoint isn't above the wallpad's reading: the
        valve won't open on that pulse."""
        low = state.current_temp is not None and temp <= state.current_temp
        if low and not state.wall_low:
            LOGGER.warning(
                "듀티 사이클 객실 %s: 월패드 설정 온도 %g 가 월패드 온도 %g 보다 "
                "높지 않아서 밸브가 안 열릴 거예요. 벽에서 설정 온도를 올려 주세요 / "
                "room %s: the wall setpoint %g isn't above the wallpad's reading "
                "%g, so the valve won't open. Raise the setpoint on the wall unit",
                state.room, temp, state.current_temp,
                state.room, temp, state.current_temp,
            )
        state.wall_low = low
