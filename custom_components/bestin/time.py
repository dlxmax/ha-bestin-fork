"""Time platform for BESTIN: the night setback start and end.

야간 setback 을 시작하고 끝낼 시각이에요. 난방 기기 페이지에 있고, 바꾸면
다음 틱부터 바로 적용돼요.
When the night setback starts and ends. They are on the heating device
page, and a change applies from the next tick.
"""

from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .hub import BestinHub
from .iparkapp_const import CONF_NIGHT_SETBACK_END, CONF_NIGHT_SETBACK_START
from .room_settings import HeatingSetting, setup_room_settings


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> bool:
    """Setup time platform."""
    hub: BestinHub = BestinHub.get_hub(hass, entry)
    setup_room_settings(
        hass, entry, hub,
        lambda support: support[1], None, async_add_entities,
        whole_device=(NightSetbackStart, NightSetbackEnd),
    )
    return True


class NightSetbackStart(HeatingSetting, TimeEntity):
    """야간 setback 시작 / When the night setback starts."""

    KEY = "night_setback_start"

    @property
    def native_value(self) -> time:
        return self.setback.start

    async def async_set_value(self, value: time) -> None:
        self.set_setback(
            CONF_NIGHT_SETBACK_START, value.strftime("%H:%M:%S"), start=value
        )


class NightSetbackEnd(HeatingSetting, TimeEntity):
    """야간 setback 끝 / When the night setback ends."""

    KEY = "night_setback_end"

    @property
    def native_value(self) -> time:
        return self.setback.end

    async def async_set_value(self, value: time) -> None:
        self.set_setback(
            CONF_NIGHT_SETBACK_END, value.strftime("%H:%M:%S"), end=value
        )
