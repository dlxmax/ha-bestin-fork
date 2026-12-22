"""Button platform for BESTIN.

공동현관 문열기와 엘리베이터 호출은 누르면 한 번 일어나는 동작이라 버튼이에요.
v1.4.36 까지 엘리베이터는 스위치였어요.
Lobby doors and elevator calls happen once per press, so they are buttons.
Up to v1.4.36 the elevator calls were switches.

2.0 에는 기기를 바로 한 번씩 읽는 '지금 새로 읽기' 버튼도 있어요.
2.0 also has a "Refresh now" button that reads the devices once, at once.
"""

from __future__ import annotations

from homeassistant.components.button import (
    DOMAIN as BUTTON_DOMAIN,
    ButtonEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, NEW_BUTTON, SMART_HOME_2
from .device import BestinDevice
from .hub import BestinHub

DEVICE_ICON = {
    "elevator": "mdi:elevator-down",
    "elevator:up": "mdi:elevator-up",
    "lobby": "mdi:door-open",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> bool:
    """Setup button platform."""
    hub: BestinHub = BestinHub.get_hub(hass, entry)
    hub.entity_groups[BUTTON_DOMAIN] = set()

    @callback
    def async_add_button(devices=None):
        if devices is None:
            devices = hub.api.get_devices_from_domain(BUTTON_DOMAIN)

        entities = [
            BestinButton(device, hub)
            for device in devices
            if device.unique_id not in hub.entity_groups[BUTTON_DOMAIN]
        ]

        if entities:
            async_add_entities(entities)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, hub.async_signal_new_device(NEW_BUTTON), async_add_button
        )
    )
    async_add_button()
    if getattr(hub.api, "version", None) == SMART_HOME_2:
        async_add_entities([RefreshButton(hub)])


class RefreshButton(ButtonEntity):
    """기기를 지금 한 번씩 읽어요 / Reads the devices once, now."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "refresh"

    def __init__(self, hub: BestinHub) -> None:
        """Attach to the hub device."""
        self.hub = hub
        self._attr_unique_id = f"{hub.hub_id}_refresh"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, str(hub.hub_id))})

    async def async_press(self) -> None:
        """Start the reads, or say why not."""
        if (refused := self.hub.api.start_refresh()) is not None:
            reason, minutes = refused
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key=reason,
                translation_placeholders={"minutes": str(minutes)},
            )


class BestinButton(BestinDevice, ButtonEntity):
    """Lobby door or elevator call."""

    TYPE = BUTTON_DOMAIN

    def __init__(self, device, hub: BestinHub):
        """Initialize the button."""
        super().__init__(device, hub)
        device_type = self._device_info.device_type
        self._attr_icon = DEVICE_ICON.get(device_type)
        # 공식 앱처럼 하향·상향 호출을 나눠요 (#8).
        # Down and up calls, as in the official app (#8).
        if device_type == "elevator":
            self._attr_name = "Elevator down"
        elif device_type == "elevator:up":
            self._attr_name = "Elevator up"
        elif device_type == "lobby":
            # 로비폰에 보이는 이름 그대로예요. / Named as the lobby phone shows it.
            self._attr_name = getattr(hub.api, "lobby_doors", {}).get(
                str(self._device_info.room), self._device_info.name
            )

    async def async_press(self) -> None:
        """Open the lobby door or call the elevator once."""
        await self.enqueue_command(switch=STATE_ON)
