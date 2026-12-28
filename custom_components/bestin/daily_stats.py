"""하루 단위 통계 / Daily figures for dashboard charts.

두 가지를 HA 장기 통계에 넣어요. 대시보드의 통계 그래프 카드가 날마다 막대로
보여 줄 수 있어요.
- 전기: 2.0 서버의 하루 사용량 (앱의 일별 에너지). 처음 읽을 때 서버에 남은
  날들을 채우고, 그 뒤로는 최근 며칠을 덮어써요.
- 난방 밸브 열린 시간: 기록에 남은 온도조절기의 hvac_action 에서 셉니다.
  세대 정유량 밸브라 방 루프가 몇 개 열리든 흐르는 양은 같아서, 어느 방이든
  열려 있던 시간 (겹치면 한 번) 이 난방수 사용량을 따라가요. 2.0 서버의 난방
  사용량은 하루 0.01 m³ 단위라 그래프로 쓰기엔 거칠어요.

Two series go into HA's long-term statistics, so a dashboard Statistics
Graph card can show them as daily bars.
- Electricity: the 2.0 server's daily use (the app's daily energy). The
  first read fills in the days the server still has; later reads overwrite
  the last few days.
- Heating valve open time: counted from the thermostats' recorded
  hvac_action. A flat has one constant-flow valve, so the same water flows
  however many room loops are open; the time any room is open (overlaps
  counted once) follows the heating water used. The 2.0 server's heating
  use comes in 0.01 m³ steps a day, too coarse to chart.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Iterable

from homeassistant.core import HomeAssistant

from .const import DOMAIN, LOGGER

STAT_ELECTRICITY = f"{DOMAIN}:electricity_daily"
STAT_VALVE_OPEN = f"{DOMAIN}:heating_valve_open"


def room_valve_stat_id(room: int) -> str:
    """방 하나의 밸브 열린 시간 통계 / One room's valve open time statistic."""
    return f"{STAT_VALVE_OPEN}_room_{room}"

HOUR = timedelta(hours=1)


# ---------------------------------------------------------------------------
# 순수 계산 / Pure calculations
# ---------------------------------------------------------------------------


def merge(intervals: Iterable[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    """겹치는 구간을 합쳐요 / Merge overlapping intervals."""
    merged: list[list[datetime]] = []
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(s, e) for s, e in merged]


def open_intervals(
    changes: dict[str, list[tuple[datetime, bool]]], end: datetime
) -> list[tuple[datetime, datetime]]:
    """방마다 열린 구간, 합쳐서 / When any room's valve was open, merged.

    ``changes`` holds each entity's (time, open) rows in time order. A room
    still open at the last row counts as open until ``end``.
    """
    spans = []
    for rows in changes.values():
        opened: datetime | None = None
        for at, is_open in rows:
            if is_open and opened is None:
                opened = at
            elif not is_open and opened is not None:
                spans.append((opened, at))
                opened = None
        if opened is not None:
            spans.append((opened, end))
    return merge(spans)


def minutes_per_hour(
    intervals: list[tuple[datetime, datetime]], start: datetime, end: datetime
) -> list[tuple[datetime, float]]:
    """시간마다 열린 분 / Open minutes in each hour from ``start`` (on the
    hour) up to ``end``, the last hour partial."""
    hours = []
    hour = start
    while hour < end:
        nxt = hour + HOUR
        top = min(nxt, end)
        seconds = sum(
            (min(e, top) - max(s, hour)).total_seconds()
            for s, e in intervals
            if s < top and e > hour
        )
        hours.append((hour, round(seconds / 60, 2)))
        hour = nxt
    return hours


def with_sums(
    values: list[tuple[datetime, float]], base: float
) -> list[tuple[datetime, float, float]]:
    """누적 합을 붙여요 / Add the running sum, starting from ``base``."""
    out = []
    total = base
    for start, value in values:
        total = round(total + value, 3)
        out.append((start, value, total))
    return out


def daily_electricity(rows: Any) -> dict[date, float]:
    """서버의 일별 행에서 날짜별 전기 / Electricity per day from the
    server's daily rows (01 is electricity, as in the monthly rows)."""
    days: dict[date, float] = {}
    if not isinstance(rows, list):
        return days
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            day = date(
                int(row["ENERGY_YEAR"]), int(row["ENERGY_MONTH"]), int(row["ENERGY_DAY"])
            )
            value = float(row["ENERGY_USE01"])
        except (KeyError, TypeError, ValueError):
            continue
        days[day] = value
    return days


def valve_open(attributes: dict[str, Any]) -> bool:
    """이 기록에서 밸브가 열렸나 / Was the valve open in this row?

    월패드 설정 온도가 월패드 온도보다 높지 않은 펄스는 밸브를 못 열어서 세지 않아요.
    A pulse whose wall setpoint isn't above the wallpad's reading doesn't
    open the valve, so it isn't counted.
    """
    if attributes.get("duty_cycle_wall_setpoint_low"):
        return False
    return (
        attributes.get("hvac_action") == "heating"
        or attributes.get("duty_cycle_phase") == "on"
    )


# ---------------------------------------------------------------------------
# HA 장기 통계 / HA long-term statistics
# ---------------------------------------------------------------------------


def _metadata(statistic_id: str, name: str, unit: str, unit_class: str) -> dict:
    meta: dict[str, Any] = {
        "has_sum": True,
        "name": name,
        "source": DOMAIN,
        "statistic_id": statistic_id,
        "unit_class": unit_class,
        "unit_of_measurement": unit,
    }
    try:
        from homeassistant.components.recorder.models import StatisticMeanType

        meta["mean_type"] = StatisticMeanType.NONE
    except ImportError:
        meta["has_mean"] = False
    return meta


async def _sum_before(
    hass: HomeAssistant, statistic_id: str, before: datetime, days: int
) -> float:
    """``before`` 바로 전 행의 누적 합 / The sum of the last row before
    ``before`` within ``days``, or 0 when there is none."""
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import statistics_during_period

    def _load() -> float:
        rows = statistics_during_period(
            hass, before - timedelta(days=days), before, {statistic_id}, "hour",
            None, {"sum"},
        ).get(statistic_id, [])
        return float(rows[-1].get("sum") or 0.0) if rows else 0.0

    return await get_instance(hass).async_add_executor_job(_load)


async def _last_start(hass: HomeAssistant, statistic_id: str) -> datetime | None:
    """마지막 행의 시작 / When the last row starts, or None."""
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import get_last_statistics
    from homeassistant.util import dt as dt_util

    def _load():
        return get_last_statistics(hass, 1, statistic_id, False, {"sum"}).get(statistic_id)

    rows = await get_instance(hass).async_add_executor_job(_load)
    if not rows:
        return None
    start = rows[0]["start"]
    return dt_util.utc_from_timestamp(start) if isinstance(start, (int, float)) else start


def _write(
    hass: HomeAssistant, meta: dict, points: list[tuple[datetime, float, float]]
) -> None:
    from homeassistant.components.recorder.statistics import async_add_external_statistics

    if points:
        async_add_external_statistics(
            hass, meta,
            [{"start": start, "state": value, "sum": total} for start, value, total in points],
        )


def recorder_ready(hass: HomeAssistant) -> bool:
    return "recorder" in hass.config.components


async def async_import_electricity(hass: HomeAssistant, days: dict[date, float]) -> None:
    """날짜별 전기를 통계로 / Write electricity per day as statistics.

    One row per day at local midnight, holding that day's use, so a daily
    "change" is that day's use. Days the server left out get no row.
    """
    from homeassistant.util import dt as dt_util

    if not days or not recorder_ready(hass):
        return
    ordered = sorted(days)
    starts = [
        (dt_util.start_of_local_day(day), days[day]) for day in ordered
    ]
    # 서버가 며칠씩 빠뜨리기도 해서 넉넉히 거슬러 봐요.
    # The server sometimes leaves out days, so look well back.
    base = await _sum_before(hass, STAT_ELECTRICITY, starts[0][0], 62)
    _write(
        hass,
        _metadata(STAT_ELECTRICITY, "BESTIN electricity per day", "kWh", "energy"),
        with_sums(starts, base),
    )


class ValveOpenTime:
    """난방 밸브 열린 시간 / Heating valve open time, from the recorder.

    Each update rereads the thermostats' history from the hour before
    today (or from the last written hour after a long stop, or the whole
    history on the first run) and rewrites those hours.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entity_ids: Any,
        statistic_id: str = STAT_VALVE_OPEN,
        name: str = "BESTIN heating valve open time",
    ) -> None:
        self.hass = hass
        # 집 전체 또는 방 하나 / The whole flat, or one room.
        self.statistic_id = statistic_id
        self.name = name
        # 호출할 때마다 온도조절기 목록을 다시 받아요.
        # Called each time, so thermostats added later are counted.
        self._entity_ids = entity_ids
        self.today_min: float | None = None

    async def async_update(self) -> float | None:
        from homeassistant.util import dt as dt_util

        if not recorder_ready(self.hass):
            return None
        entity_ids = list(self._entity_ids())
        if not entity_ids:
            return None
        now = dt_util.now()
        today = dt_util.start_of_local_day()
        start = today - HOUR
        last = await _last_start(self.hass, self.statistic_id)
        if last is None:
            from homeassistant.components.recorder import get_instance

            keep = getattr(get_instance(self.hass), "keep_days", 10)
            start = today - timedelta(days=keep)
        elif last < start:
            start = last
        start = start.replace(minute=0, second=0, microsecond=0)
        changes = await self._load_changes(entity_ids, start)
        intervals = open_intervals(changes, now)
        if last is None:
            # 처음엔 밸브가 처음 열린 날부터 써요 (그 전은 모르는 시간이에요).
            # 시간을 세기 전에 시작을 옮겨요: 기록 보관 기간(purge_keep_days)이
            # 길면 빈 시간이 수십만 개라 이벤트 루프가 멈춰요.
            # The first run starts at the day the valves first opened: before
            # that the wallpad ran them and nothing was recorded. Move the
            # start before counting: with a long purge_keep_days the empty
            # hours number in the hundreds of thousands and block the event loop.
            if not intervals:
                self.today_min = 0.0
                return self.today_min
            start = dt_util.start_of_local_day(intervals[0][0])
        hours = minutes_per_hour(intervals, start, now)
        # 시간 행은 빈틈없이 이어져서 바로 전 시간이면 돼요.
        # Hour rows run without gaps, so the hour before is enough.
        base = (
            await _sum_before(self.hass, self.statistic_id, hours[0][0], 2) if hours else 0.0
        )
        _write(
            self.hass,
            _metadata(self.statistic_id, self.name, "min", "duration"),
            with_sums(hours, base),
        )
        self.today_min = round(sum(m for h, m in hours if h >= today), 1)
        return self.today_min

    async def _load_changes(
        self, entity_ids: list[str], start: datetime
    ) -> dict[str, list[tuple[datetime, bool]]]:
        from homeassistant.components.recorder import get_instance, history

        def _load():
            return history.get_significant_states(
                self.hass, start, None, entity_ids,
                include_start_time_state=True,
                significant_changes_only=False,
                minimal_response=False,
                no_attributes=False,
            )

        try:
            states = await get_instance(self.hass).async_add_executor_job(_load)
        except Exception as ex:  # noqa: BLE001
            LOGGER.debug("valve open time: history read failed: %s", ex)
            return {}
        changes: dict[str, list[tuple[datetime, bool]]] = {}
        for entity_id, rows in states.items():
            out = []
            for row in rows:
                attrs = getattr(row, "attributes", None) or {}
                out.append((max(row.last_updated, start), valve_open(attrs)))
            changes[entity_id] = out
        return changes
