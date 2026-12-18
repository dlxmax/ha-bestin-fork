"""Fan platform for BESTIN"""

from __future__ import annotations

from typing import Any, Optional

from homeassistant.components.fan import (
    DOMAIN as FAN_DOMAIN,
    ATTR_PRESET_MODE,
    ATTR_PRESET_MODES,
    FanEntity,
    FanEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON, STATE_OFF, ATTR_STATE, WIND_SPEED
from homeassistant.core import callback, HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util.percentage import (
    ordered_list_item_to_percentage,
    percentage_to_ordered_list_item,
)

from .const import (
    CONF_VERSION,
    SMART_HOME_2,
    UNITE3_VERSION,
    SPEED_STR_LOW,
    NEW_FAN,
    PRESET_NV,
)
from .device import BestinDevice
from .hub import BestinHub


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> bool:
    """Setup fan platform."""
    hub: BestinHub = BestinHub.get_hub(hass, entry)
    hub.entity_groups[FAN_DOMAIN] = set()

    @callback
    def async_add_fan(devices=None):
        if devices is None:
            devices = hub.api.get_devices_from_domain(FAN_DOMAIN)

        entities = [
            BestinFan(device, hub) 
            for device in devices 
            if device.unique_id not in hub.entity_groups[FAN_DOMAIN]
        ]

        if entities:
            async_add_entities(entities)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, hub.async_signal_new_device(NEW_FAN), async_add_fan
        )
    )
    async_add_fan()


class BestinFan(BestinDevice, FanEntity):
    """Defined the Fan."""
    TYPE = FAN_DOMAIN

    def __init__(self, device, hub) -> None:
        """Initialize the fan."""
        super().__init__(device, hub)
        # 모든 게이트웨이가 dict state 를 보냅니다 (controller / center 는 원래
        # 부터, iparkapp 는 v1.4.6 부터 — 그 전에는 normalize_status 로 bool
        # 만 넘어와 fan 플랫폼이 통째로 깨졌습니다). isinstance 가드는 잠재적
        # 비-dict state 에 대한 cheap insurance 로 유지.
        # All gateways emit dict state for ventil now (controller / center
        # always have; iparkapp from v1.4.6 — earlier versions passed bare
        # bool from normalize_status which broke the entire fan platform).
        # Keep the isinstance guard as cheap insurance against future
        # regressions.
        self._version_exists = getattr(hub.api, CONF_VERSION, False)
        self._is_v2 = self._version_exists in (SMART_HOME_2, UNITE3_VERSION)

        self._supported_features = (
            FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF
        )
        state = self._device_info.state
        if isinstance(state, dict):
            self._speed_list = state.get("speed_list")
            self._preset_modes = state.get(ATTR_PRESET_MODES)
            if self._speed_list:
                self._supported_features |= FanEntityFeature.SET_SPEED
            if self._preset_modes:
                self._supported_features |= FanEntityFeature.PRESET_MODE
        else:
            # iparkapp: simple on/off ventil, no speed levels / presets.
            self._speed_list = None
            self._preset_modes = None

    @property
    def is_on(self) -> bool:
        """Return true if fan is on."""
        state = self._device_info.state
        if isinstance(state, dict):
            return state[ATTR_STATE]
        return bool(state)

    @property
    def supported_features(self) -> FanEntityFeature:
        """Flag supported features."""
        return self._supported_features

    @property
    def percentage(self) -> Optional[int]:
        """Return the current speed percentage."""
        if not self._speed_list:
            # iparkapp ventil — no speed control, surface on/off as 0/100.
            return 100 if self.is_on else 0
        speed = self._device_info.state[WIND_SPEED]
        # 로컬 RS-485 는 꺼진 팬의 속도를 문자열 "off" 가 아닌 숫자 0 으로 보냅니다.
        # 목록에 없는 값이면 ValueError 대신 0 을 돌려줍니다.
        # (pjb5592 님 포크에서 찾은 문제)
        # Local RS-485 reports a stopped fan's speed as the number 0, not "off".
        # A value outside the speed list returns 0 instead of raising ValueError.
        # (Found in pjb5592's fork.)
        if speed == STATE_OFF or speed not in self._speed_list:
            return 0
        return ordered_list_item_to_percentage(self._speed_list, speed)

    @property
    def speed_count(self) -> int:
        """Return the number of speeds the fan supports."""
        return len(self._speed_list) if self._speed_list else 1

    async def async_set_percentage(self, percentage: int) -> None:
        """Set the speed percentage of the fan."""
        if percentage == 0:
            await self.enqueue_command(STATE_OFF if self._version_exists else False)
        else:
            percentage = percentage_to_ordered_list_item(self._speed_list, percentage)
            # Smart Home 2.0 은 공식 앱처럼 꺼진 상태에서도 풍량을 그대로 보냅니다.
            # On Smart Home 2.0 the official app sends the speed even when off.
            if percentage == SPEED_STR_LOW and self.is_on is False and not self._is_v2:
                await self.enqueue_command(STATE_ON)
            else:
                await self.enqueue_command(set_percentage=percentage)

    @property
    def preset_mode(self) -> str:
        """Return the preset mode."""
        return self._device_info.state[ATTR_PRESET_MODE]

    @property
    def preset_modes(self) -> list:
        """Return the list of available preset modes."""
        return self._preset_modes

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set the preset mode of the fan."""
        await self.enqueue_command(preset_mode=preset_mode == PRESET_NV)

    async def async_turn_on(
        self,
        speed: Optional[str] = None,
        percentage: Optional[int] = None,
        preset_mode: Optional[str] = None,
        **kwargs: Any,
    ) -> None:
        """Turn on fan."""
        # Smart Home 2.0 한정: Matter (SmartThings 등) 은 turn_on 에 percentage
        # 를 같이 보냅니다. 버리면 항상 미풍으로 켜집니다 (#13).
        # Smart Home 2.0 only: Matter bridges (SmartThings etc.) send turn_on
        # with a percentage. Dropping it always started the fan at low (#13).
        if self._is_v2 and percentage is not None and self._speed_list:
            await self.async_set_percentage(percentage)
            return
        await self.enqueue_command(STATE_ON if self._version_exists else True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off fan."""
        await self.enqueue_command(STATE_OFF if self._version_exists else False)
