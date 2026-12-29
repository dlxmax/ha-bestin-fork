"""방 온도 센서 / Room temperature sensors for the 2.0 thermostats.

iparkapp.py 와 같은 규칙이에요 (그쪽 함수를 그대로 옮겼어요).
The same rules as iparkapp.py (its functions, carried over).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, UnitOfTemperature
from homeassistant.core import CoreState, HomeAssistant, State

from .const import LOGGER


def room_sensor_celsius(state: State | None) -> float | None:
    """센서 상태를 °C 숫자로 / A sensor state as °C, or None if unusable."""
    if state is None:
        return None
    try:
        value = float(state.state)
    except (TypeError, ValueError):
        return None  # unavailable / unknown / non-numeric
    if state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfTemperature.FAHRENHEIT:
        value = (value - 32) * 5 / 9
    return round(value, 2)


def room_temperature(
    hass: HomeAssistant,
    sensor_temp: float | None,
    wallpad: float | None,
    previous: float | None,
) -> float | None:
    """방 온도로 보여 줄 값 / The temperature to show for a mapped room.

    센서 값이 있으면 센서 값이에요. HA 가 시작하거나 멈추는 중에는 이전 값을
    둬요 (다시 시작할 때마다 그래프에 월패드 값이 튀지 않게). HA 가 실행 중인데
    센서가 죽어 있으면 월패드 값이에요.
    The sensor when it has a value. While HA starts or stops, keep the
    previous value, so a restart doesn't put a wallpad spike in the history
    graph. With HA running and the sensor dead, the wallpad.
    """
    if sensor_temp is not None:
        return sensor_temp
    # is_running 은 시작 중에도 참이라 상태를 직접 봐요.
    # is_running is also true while starting, so check the state itself.
    if hass.state is not CoreState.running:
        return previous
    return wallpad


def room_sensor_reading(state: State | None) -> tuple[float | None, datetime | None]:
    """센서 값과 마지막 보고 시각 / The sensor's value and when it last reported.

    시각은 듀티 사이클 제어기처럼 시스템 현지 시각이에요 (tz 없음). 지그비
    센서가 조용해지면 상태는 남아도 이 시각은 멈춰요.
    The time is naive system local time, like the duty-cycle controller's.
    When a Zigbee sensor goes quiet its state stays but this time stops.
    """
    temp = room_sensor_celsius(state)
    if temp is None or state is None:
        return temp, None
    at = getattr(state, "last_reported", None) or getattr(state, "last_updated", None)
    return temp, naive_local(at) if at is not None else None


def naive_local(at: datetime) -> datetime:
    """aware 시각을 시스템 현지 naive 시각으로 / An aware time as naive system local time."""
    return at.astimezone().replace(tzinfo=None)


async def seed_room_history(
    hass: HomeAssistant,
    controller: Any,
    room: int,
    sensor_entity: str,
    climate_entity: str | None,
) -> None:
    """기록에서 월패드와 센서의 차이를 배워요 / Learn the wallpad difference
    for one room from the recorder's last 24 h, so the fallback works right
    after a restart. Without the recorder or the climate entity, the
    controller learns live instead."""
    if climate_entity is None or "recorder" not in hass.config.components:
        return
    try:
        from homeassistant.components.recorder import get_instance, history
    except ImportError:
        return
    start = datetime.now(timezone.utc) - timedelta(hours=24)

    def _load(entity_id: str) -> list[State]:
        # 월패드 온도는 속성이라 속성만 바뀐 기록도 읽어야 해요.
        # state_changes_during_period 는 그런 기록을 빼요.
        # The wallpad temperature is an attribute, so rows where only an
        # attribute changed are needed; state_changes_during_period skips them.
        return history.get_significant_states(
            hass, start, None, [entity_id],
            include_start_time_state=True,
            significant_changes_only=False,
        ).get(entity_id, [])

    try:
        recorder = get_instance(hass)
        climate_rows = await recorder.async_add_executor_job(_load, climate_entity)
        sensor_rows = await recorder.async_add_executor_job(_load, sensor_entity)
    except Exception as ex:  # noqa: BLE001
        LOGGER.debug("room %s history for the sensor fallback failed: %s", room, ex)
        return
    wall: list[tuple[datetime, float]] = []
    for row in climate_rows:
        attrs = row.attributes
        value = attrs.get("wallpad_temperature")
        if value is None and "temperature_sensor" not in attrs:
            value = attrs.get("current_temperature")
        try:
            wall.append((naive_local(row.last_updated), float(value)))
        except (TypeError, ValueError):
            continue
    sensor = [
        (naive_local(row.last_updated), room_sensor_celsius(row)) for row in sensor_rows
    ]
    added = controller.seed_sensor_history(room, wall, sensor)
    if added:
        LOGGER.debug(
            "room %s: learned the wallpad offset from %d history samples (%.2f)",
            room, added, controller.get_room(room).wall_offset() or 0.0,
        )
