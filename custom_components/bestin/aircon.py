"""시스템 에어컨 (베스틴 3.0) / The system air conditioner on BESTIN 3.0.

The Pad app's AC page (PHC0060) changes only power and the setpoint
(16-30 °C, whole degrees); mode and fan speed are set at the unit. So this
entity offers off plus the unit's current mode, and shows the fan speed as
an attribute.

태블릿 앱의 에어컨 화면은 전원과 설정 온도(16~30도, 1도 단위)만 바꿔요.
모드와 풍량은 실내기에서 정해요.
"""

from __future__ import annotations

from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate.const import (
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature

from .device import BestinDevice

AIRCON_MIN = 16
AIRCON_MAX = 30

# The unit's mode string -> HA mode while it runs.
MODES = {
    "cool": HVACMode.COOL,
    "dehum": HVACMode.DRY,
    "blow": HVACMode.FAN_ONLY,
    "auto": HVACMode.AUTO,
    "heat": HVACMode.HEAT,
}
ACTIONS = {
    HVACMode.COOL: HVACAction.COOLING,
    HVACMode.DRY: HVACAction.DRYING,
    HVACMode.FAN_ONLY: HVACAction.FAN,
    HVACMode.HEAT: HVACAction.HEATING,
}


class BestinAircon(BestinDevice, ClimateEntity):
    """에어컨 한 대 / One AC unit."""

    TYPE = "climate"
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    if not hasattr(ClimateEntity, "native_temperature_unit"):
        _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_target_temperature_step = 1.0
    _attr_min_temp = AIRCON_MIN
    _attr_max_temp = AIRCON_MAX
    _attr_native_min_temp = AIRCON_MIN
    _attr_native_max_temp = AIRCON_MAX

    @property
    def _state(self) -> dict:
        state = self._device_info.state
        return state if isinstance(state, dict) else {}

    @property
    def _run_mode(self) -> HVACMode:
        return MODES.get(str(self._state.get("mode")), HVACMode.COOL)

    @property
    def hvac_mode(self) -> HVACMode:
        return self._run_mode if self._state.get("power") else HVACMode.OFF

    @property
    def hvac_modes(self) -> list[HVACMode]:
        return [HVACMode.OFF, self._run_mode]

    @property
    def hvac_action(self) -> HVACAction:
        if not self._state.get("power"):
            return HVACAction.OFF
        return ACTIONS.get(self._run_mode, HVACAction.IDLE)

    @property
    def current_temperature(self) -> float | None:
        return self._state.get("current")

    @property
    def native_current_temperature(self) -> float | None:
        return self._state.get("current")

    @property
    def target_temperature(self) -> float | None:
        return self._state.get("target")

    @property
    def native_target_temperature(self) -> float | None:
        return self._state.get("target")

    @property
    def extra_state_attributes(self) -> dict:
        return {
            **super().extra_state_attributes,
            "unit_mode": self._state.get("mode"),
            "fan_speed": self._state.get("fan"),
        }

    async def async_set_hvac_mode(self, hvac_mode: str) -> None:
        await self.enqueue_command(power=hvac_mode != HVACMode.OFF)

    async def async_turn_on(self) -> None:
        await self.enqueue_command(power=True)

    async def async_turn_off(self) -> None:
        await self.enqueue_command(power=False)

    async def async_set_temperature(self, **kwargs) -> None:
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self.enqueue_command(target=temperature)
        if (mode := kwargs.get("hvac_mode")) is not None:
            await self.async_set_hvac_mode(mode)
