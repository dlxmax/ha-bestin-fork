"""Switch platform for BESTIN"""

from __future__ import annotations

from homeassistant.components.switch import (
    DOMAIN as SWITCH_DOMAIN,
    SwitchEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON, STATE_OFF
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_VERSION, NEW_SWITCH
from .device import BestinDevice
from .hub import BestinHub
from .iparkapp_const import CONF_NIGHT_SETBACK
from .room_settings import HeatingSetting, RoomSetting, setup_room_settings

DEVICE_ICON = {
    "outlet": "mdi:power-socket",
    "outlet:standbycut": "mdi:power-sleep",
    "doorlock": "mdi:door-closed",
    "electric": "mdi:power-socket",
    "electric:standbycut": "mdi:power-sleep",
    "gas": "mdi:valve",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> bool:
    """Setup switch platform."""
    hub: BestinHub = BestinHub.get_hub(hass, entry)
    hub.entity_groups[SWITCH_DOMAIN] = set()

    @callback
    def async_add_switch(devices=None):
        if devices is None:
            devices = hub.api.get_devices_from_domain(SWITCH_DOMAIN)

        entities = [
            BestinSwitch(device, hub) 
            for device in devices 
            if device.unique_id not in hub.entity_groups[SWITCH_DOMAIN]
        ]

        if entities:
            async_add_entities(entities)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, hub.async_signal_new_device(NEW_SWITCH), async_add_switch
        )
    )
    async_add_switch()
    setup_room_settings(
        hass, entry, hub,
        lambda support: support[1], RoomBoost, async_add_entities,
        whole_device=(NightSetbackSwitch,),
    )


class BestinSwitch(BestinDevice, SwitchEntity):
    """Defined the Switch."""
    TYPE = SWITCH_DOMAIN
    
    def __init__(self, device, hub: BestinHub):
        """Initialize the switch."""
        super().__init__(device, hub)
        self._attr_icon = DEVICE_ICON.get(self._device_info.device_type)
        self._version_exists = getattr(hub.api, CONF_VERSION, False)
        # 엘리베이터 호출과 공동현관은 button.py 로 옮겼어요.
        # Elevator calls and lobby doors moved to button.py.

    @property
    def is_on(self) -> bool:
        """Return true if switch is on."""
        return self._device_info.state
    
    async def async_turn_on(self, **kwargs):
        """Turn on light."""
        if self._version_exists:
            if self._device_info.device_type == "gas":
                await self.enqueue_command("open")
            elif self._device_info.device_type == "electric:standbycut":
                await self.enqueue_command(switch="set")
            else:
                await self.enqueue_command(switch=STATE_ON)
        else:
            await self.enqueue_command(True)

    async def async_turn_off(self, **kwargs):
        """Turn off light."""
        if self._version_exists:
            if self._device_info.device_type == "gas":
                await self.enqueue_command("close")
            elif self._device_info.device_type == "electric:standbycut":
                await self.enqueue_command(switch="unset")
            else:
                await self.enqueue_command(switch=STATE_OFF)
        else:
            await self.enqueue_command(False)


class NightSetbackSwitch(HeatingSetting, SwitchEntity):
    """야간 setback 켜기 / Turn the night setback on or off."""

    KEY = "night_setback"

    @property
    def is_on(self) -> bool:
        return self.setback.enabled

    async def async_turn_on(self, **kwargs) -> None:
        self.set_setback(CONF_NIGHT_SETBACK, True, enabled=True)

    async def async_turn_off(self, **kwargs) -> None:
        self.set_setback(CONF_NIGHT_SETBACK, False, enabled=False)


class RoomBoost(RoomSetting, SwitchEntity):
    """방 부스트 / Boost a room for the set boost length.

    켜면 그 시간 동안 최대 속도로 데우고 (야간 한도 없이), 끝나면 저절로
    꺼져요. 끄면 바로 멈춰요. 듀티 사이클 프리셋이 돌고 있는 방에서만 돼요.
    On heats the room at the fastest rate for the boost length (ignoring the
    night cap) and turns itself off when the time is up; off stops it at
    once. Only for a room the duty cycle is running.
    """

    KEY = "boost"
    _attr_entity_category = None

    @property
    def is_on(self) -> bool:
        return self.hub.api.duty_cycle.boost_until(self.room) is not None

    @property
    def extra_state_attributes(self) -> dict:
        until = self.hub.api.duty_cycle.boost_until(self.room)
        return {"ends_at": until.astimezone().isoformat(timespec="seconds") if until else None}

    async def async_turn_on(self, **kwargs) -> None:
        if not self.hub.api.duty_cycle.start_boost(self.room):
            raise HomeAssistantError(
                f"Room {self.room} is not on a duty-cycle preset, so it cannot boost"
            )
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        self.hub.api.duty_cycle.cancel_boost(self.room)
        self.async_write_ha_state()
