"""Text platform for BESTIN: the duty-cycle pulse order.

펄스 순서는 난방 기기 페이지에 있어요. 바꾸면 통합을 다시 불러오지 않고
다음 틱부터 바로 적용돼요.
The pulse order is on the heating device page. A change applies from the
next tick, without reloading the integration.
"""

from __future__ import annotations

from homeassistant.components.text import TextEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .hub import BestinHub
from .iparkapp_const import CONF_DUTY_PULSE_ORDER
from .room_settings import HeatingSetting, setup_room_settings


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> bool:
    """Setup text platform."""
    hub: BestinHub = BestinHub.get_hub(hass, entry)
    setup_room_settings(
        hass, entry, hub,
        lambda support: support[1], None, async_add_entities,
        whole_device=(PulseOrder,),
    )
    return True


class PulseOrder(HeatingSetting, TextEntity):
    """펄스 순서 "5,3,4,2,1" / The pulse order, like "5,3,4,2,1"."""

    KEY = "duty_pulse_order"
    _attr_native_max = 40
    _attr_pattern = r"^[0-9, ]*$"

    @property
    def native_value(self) -> str:
        return ",".join(map(str, self.hub.api.duty_cycle.pulse_order))

    async def async_set_value(self, value: str) -> None:
        duty_cycle = self.hub.api.duty_cycle
        duty_cycle.set_pulse_order(value)
        self.save_option(
            CONF_DUTY_PULSE_ORDER, ",".join(map(str, duty_cycle.pulse_order)) or None
        )
        self.async_write_ha_state()
