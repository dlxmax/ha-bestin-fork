"""Cover platform for BESTIN.

아이파크 3.0 의 전동커튼과 전동루버예요. 커튼은 열기·닫기·멈춤, 루버는 앱처럼
상태만 보여요.
The iPark 3.0 curtains and louver. Curtains open, close and stop; the louver
only shows its state, as in the app.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.cover import (
    DOMAIN as COVER_DOMAIN,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import NEW_COVER
from .device import BestinDevice
from .hub import BestinHub


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> bool:
    """Setup cover platform."""
    hub: BestinHub = BestinHub.get_hub(hass, entry)
    hub.entity_groups[COVER_DOMAIN] = set()

    @callback
    def async_add_cover(devices=None):
        if devices is None:
            devices = hub.api.get_devices_from_domain(COVER_DOMAIN)

        entities = [
            BestinCover(device, hub)
            for device in devices
            if device.unique_id not in hub.entity_groups[COVER_DOMAIN]
        ]

        if entities:
            async_add_entities(entities)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, hub.async_signal_new_device(NEW_COVER), async_add_cover
        )
    )
    async_add_cover()


class BestinCover(BestinDevice, CoverEntity):
    """A curtain (open, close, partially_open) or the louver (open, close, ing)."""

    TYPE = COVER_DOMAIN

    def __init__(self, device, hub) -> None:
        super().__init__(device, hub)
        if self._device_info.device_type == "louver":
            self._attr_device_class = CoverDeviceClass.SHUTTER
            self._attr_supported_features = CoverEntityFeature(0)
        else:
            self._attr_device_class = CoverDeviceClass.CURTAIN
            self._attr_supported_features = (
                CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE | CoverEntityFeature.STOP
            )

    @property
    def is_closed(self) -> bool | None:
        # "none" (not connected) and "unkwon" (sic, no reply) show as unknown.
        state = self._device_info.state
        if state == "close":
            return True
        if state in ("open", "partially_open"):
            return False
        return None

    @property
    def is_opening(self) -> bool:
        # The louver says "ing" while it moves, without a direction.
        return False

    @property
    def is_closing(self) -> bool:
        return False

    async def async_open_cover(self, **kwargs: Any) -> None:
        await self.enqueue_command("open")

    async def async_close_cover(self, **kwargs: Any) -> None:
        await self.enqueue_command("close")

    async def async_stop_cover(self, **kwargs: Any) -> None:
        await self.enqueue_command("stop")
