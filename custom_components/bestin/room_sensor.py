"""방 온도 센서 / Room temperature sensors for the 2.0 thermostats.

iparkapp.py 와 같은 규칙이에요 (그쪽 함수를 그대로 옮겼어요).
The same rules as iparkapp.py (its functions, carried over).
"""

from __future__ import annotations

from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, UnitOfTemperature
from homeassistant.core import CoreState, HomeAssistant, State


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
