"""Select platform for BESTIN: each room's thermometer and night pulses.

방을 어느 온도계로 제어하고 보여 줄지 골라요: 월패드, 또는 HA 의 온도
센서. 온도조절기 기기 페이지에 있고, 바꾸면 다시 불러오지 않고 바로 적용돼요.
Pick which thermometer a room is controlled on and shows: the wallpad, or
any HA temperature sensor. It is on the thermostat device page, and a
change applies at once without a reload.
"""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_DEVICE_CLASS, ATTR_FRIENDLY_NAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .duty_cycle import SETBACK_PULSES_RANGE
from .hub import BestinHub
from .iparkapp_const import night_room_key, room_temp_sensor_key
from .room_settings import RoomSetting, setup_room_settings

# 월패드 자체 온도 / The wallpad's own reading.
WALLPAD = "wallpad"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> bool:
    """Setup select platform."""
    hub: BestinHub = BestinHub.get_hub(hass, entry)
    setup_room_settings(
        hass, entry, hub,
        lambda support: support[0], RoomThermometer, async_add_entities,
    )
    # 듀티 사이클이 있는 경로만 (밸브 열림 시간과 같은 조건).
    # Only routes with the duty cycle (the same test as the valve open time).
    setup_room_settings(
        hass, entry, hub,
        lambda support: support[1], RoomNightPulses, async_add_entities,
    )
    return True


class RoomThermometer(RoomSetting, SelectEntity):
    """방의 온도계 / A room's thermometer."""

    KEY = "thermometer"

    def _sensors(self) -> dict[str, str]:
        """보여 줄 이름 → entity_id / Shown name to entity_id, sorted.

        이름이 겹치면 entity_id 를 붙여요. 고른 센서가 사라졌어도 목록에 남겨요.
        A duplicate name gets its entity_id appended. The picked sensor stays
        listed even if it has gone.
        """
        found: dict[str, str] = {}
        for state in self.hass.states.async_all("sensor"):
            if state.attributes.get(ATTR_DEVICE_CLASS) != "temperature":
                continue
            name = state.attributes.get(ATTR_FRIENDLY_NAME) or state.entity_id
            if name in found or name == WALLPAD:
                name = f"{name} ({state.entity_id})"
            found[name] = state.entity_id
        current = self.hub.api.room_sensors.get(self.room)
        if current and current not in found.values():
            found[current] = current
        return dict(sorted(found.items(), key=lambda item: item[0].casefold()))

    @property
    def options(self) -> list[str]:
        return [WALLPAD, *self._sensors()]

    @property
    def current_option(self) -> str:
        current = self.hub.api.room_sensors.get(self.room)
        if not current:
            return WALLPAD
        for name, entity_id in self._sensors().items():
            if entity_id == current:
                return name
        return current

    @property
    def extra_state_attributes(self) -> dict[str, str | None]:
        return {"sensor_entity_id": self.hub.api.room_sensors.get(self.room)}

    async def async_select_option(self, option: str) -> None:
        entity_id = None if option == WALLPAD else self._sensors().get(option)
        if option != WALLPAD and entity_id is None:
            return
        self.hub.api.set_room_sensor(self.room, entity_id)
        self.save_option(room_temp_sensor_key(self.room), entity_id)
        self.async_write_ha_state()


# 방별 야간 펄스 선택지: 집 값을 따르기, 한도 없음, 또는 시간당 횟수.
# Per-room night pulse choices: follow the house value, no cap, or a count.
NIGHT_HOUSE = "house"
NIGHT_OFF = "off"
NIGHT_COUNTS = tuple(
    f"{n / 2:g}" for n in range(int(SETBACK_PULSES_RANGE[0] * 2), int(SETBACK_PULSES_RANGE[1] * 2) + 1)
)


class RoomNightPulses(RoomSetting, SelectEntity):
    """방의 야간 시간당 펄스 / A room's night pulses an hour.

    "house" 는 난방 전체의 야간 펄스를 따르고, "off" 는 이 방을 야간 한도에서
    빼요. "house" follows the heating-wide night pulses; "off" leaves this
    room out of the night cap.
    """

    KEY = "night_pulses"
    _attr_options = [NIGHT_HOUSE, NIGHT_OFF, *NIGHT_COUNTS]

    @property
    def current_option(self) -> str:
        value = self.hub.api.duty_cycle.room_night_setting(self.room)
        if value is None:
            return NIGHT_HOUSE
        if value <= 0:
            return NIGHT_OFF
        return f"{value:g}"

    @property
    def extra_state_attributes(self) -> dict:
        pulses = self.hub.api.duty_cycle.night_pulses_for(self.room)
        return {"pulses_per_hour": pulses}

    async def async_select_option(self, option: str) -> None:
        if option not in self._attr_options:
            return
        saved = None if option == NIGHT_HOUSE else option
        self.hub.api.duty_cycle.set_room_night_pulses(self.room, saved)
        self.save_option(night_room_key(self.room), saved)
        self.async_write_ha_state()
